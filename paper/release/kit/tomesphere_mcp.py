"""Offline MCP server for the Tomesphere snapshot: the tools of the hosted server (search_papers, get_paper,
similar_papers, citations, references, get_full_text, get_figures, get_entities), answered from a local copy of the
release with no network access.

    pip install "mcp>=1.2" duckdb numpy pyarrow tantivy
    python tomesphere_mcp.py build DATA [INDEX]    # once: BM25 index and SPECTER2 matrix (INDEX defaults to DATA/_offline)
    python tomesphere_mcp.py serve DATA [INDEX]    # MCP server on stdio

DATA is the downloaded dataset folder, or its sample/ folder. Tables that were not downloaded are skipped, and the
tools that need them say so. To add it to an MCP client, e.g. Claude Code:

    claude mcp add tomesphere-offline -- python /path/to/tomesphere_mcp.py serve /path/to/DATA

Differences from the hosted server: search is BM25 over title, abstract and summary, so its hits can differ from the
hosted search; figures come as labels and captions (the release has no images); get_structure (UniProt and AlphaFold
lookups) is left out because it needs the network. For the full release the index takes about 20 GB, most of it the
SPECTER2 matrix (8.6M x 768, float16).
"""
import os
import re
import sys
import time

import duckdb
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import tantivy
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

TABLES = ("papers", "summaries", "abstracts_nc", "entities_llm", "entities_pubtator", "links", "citations",
          "citations_external", "fulltext", "fulltext_nc", "fulltext_arxiv", "arxiv_pwc", "arxiv_links",
          "arxiv_reviews", "vectors_specter2")
DIM = 768
STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "into", "is", "it", "its", "of", "on",
        "or", "that", "the", "their", "this", "to", "was", "were", "which", "with", "what", "how", "does", "do",
        "not", "no", "than", "then", "there", "these", "those", "via", "using", "based"}
ARXIV = re.compile(r"^(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Za-z]{2})?/\d{7})$")


class Release:
    def __init__(self, data: str, index: str | None = None):
        self.data = os.path.abspath(data)
        self.index = os.path.abspath(index or os.path.join(self.data, "_offline"))
        self.con = duckdb.connect()
        self.have = set()
        for t in TABLES:
            d = os.path.join(self.data, t)
            if os.path.isdir(d) and any(f.endswith(".parquet") for f in os.listdir(d)):
                src = os.path.join(d, "*.parquet")
            elif os.path.exists(d + ".parquet"):  # the sample/ folder: one file per table
                src = d + ".parquet"
            else:
                continue
            self.con.sql(f"create view {t} as select * from read_parquet('{src.replace(chr(39), chr(39) * 2)}')")
            self.have.add(t)

    def q(self, sql: str, params=()) -> list[tuple]:
        return self.con.cursor().execute(sql, list(params)).fetchall()

    def need(self, *tables: str):
        missing = [t for t in tables if t not in self.have]
        if missing:
            raise LookupError(f"table(s) {', '.join(missing)} not found in {self.data}; download them to use this tool")

    def resolve(self, raw: str) -> str:
        """The release id for an arXiv id (any version, URL), PMCID, PMID, DOI or OpenAlex id."""
        self.need("papers")
        s = raw.strip()
        s = re.sub(r"(?i)^(https?://)?(www\.)?(arxiv\.org/(abs|pdf|html)/|(dx\.)?doi\.org/|openalex\.org/)", "", s)
        s = re.sub(r"(?i)^(arxiv|doi|pmid|pmcid):\s*", "", s).removesuffix(".pdf").strip()
        if ARXIV.match(re.sub(r"v\d+$", "", s)):
            s = re.sub(r"v\d+$", "", s)
        if re.match(r"(?i)^pmc\d+$", s):
            s = s.upper()
        if r := self.q("select id from papers where id = ? limit 1", [s]):
            return r[0][0]
        r = self.q("""select id from papers where lower(id) = lower($1) or lower(doi) = lower($1) or pmid = $1
                      or openalex_id = $1 or pmcid = $1 or arxiv_id = $1 limit 1""", [s])
        if not r:
            raise LookupError(f"{raw} is not in the snapshot (try an arXiv id, PMCID, PMID, DOI or OpenAlex id)")
        return r[0][0]

    def briefs(self, ids: list[str]) -> dict[str, tuple]:
        """id -> (title, date, citation_count, tldr) for a list of ids."""
        if not ids:
            return {}
        tldr = "s.tldr" if "summaries" in self.have else "null"
        join = "left join summaries s using (id)" if "summaries" in self.have else ""
        rows = self.q(f"""select p.id, p.title, p.date, p.citation_count, {tldr} from papers p {join}
                          where list_contains($1, p.id)""", [ids])
        return {r[0]: r[1:] for r in rows}


def hit_lines(rel: Release, ids: list[str], extra: dict | None = None) -> str:
    b = rel.briefs(ids)
    out = []
    for n, i in enumerate(ids, 1):
        title, date, cites, tldr = b.get(i, ("(not in this download)", "", None, None))
        meta = " · ".join(x for x in (str(date or "")[:4], f"{cites:,} citations" if cites else "",
                                       (extra or {}).get(i, "")) if x)
        out.append(f"{n}. [{i}] {title}" + (f" ({meta})" if meta else "") + (f"\n   {tldr[:260]}" if tldr else ""))
    return "\n".join(out)


def page(text: str, max_chars: int = 24000, offset: int = 0) -> str:
    """max_chars of text from offset, saying where it was cut so the next call can go on (as the hosted
    get_full_text does): agent harnesses cap a tool result (Inspect at 16 KiB), so a long paper is read in pages."""
    cap, start = max(1000, int(max_chars or 24000)), max(0, int(offset or 0))
    if start >= len(text):
        return f"offset {start} is past the end ({len(text):,} characters)."
    end = start + cap
    out = text[start:end]
    if start:
        out = f"…(characters {start:,}–{min(end, len(text)):,} of {len(text):,})\n\n" + out
    if end < len(text):
        out += f"\n\n…(cut at {end:,} of {len(text):,} characters; call again with offset={end} for the rest, or raise max_chars)"
    return out


# ---------------------------------------------------------------- build

def build(rel: Release):
    os.makedirs(rel.index, exist_ok=True)
    build_bm25(rel)
    if "vectors_specter2" in rel.have:
        build_vectors(rel)


def bm25_schema() -> tantivy.Schema:
    b = tantivy.SchemaBuilder()
    b.add_text_field("id", stored=True, tokenizer_name="raw")
    b.add_text_field("date", stored=True, tokenizer_name="raw")
    b.add_unsigned_field("year", fast=True, indexed=True)
    b.add_text_field("title", stored=True, tokenizer_name="en_stem", index_option="position")
    b.add_text_field("abstract", stored=False, tokenizer_name="en_stem", index_option="position")
    b.add_text_field("tldr", stored=True, tokenizer_name="en_stem", index_option="position")
    return b.build()


def build_bm25(rel: Release):
    rel.need("papers")
    out = os.path.join(rel.index, "bm25")
    os.makedirs(out, exist_ok=True)
    abstract = "coalesce(p.abstract, a.abstract)" if "abstracts_nc" in rel.have else "p.abstract"
    tldr = "s.tldr" if "summaries" in rel.have else "null"
    sql = f"""select p.id, p.date, p.title, {abstract}, {tldr} from papers p
              {"left join abstracts_nc a using (id)" if "abstracts_nc" in rel.have else ""}
              {"left join summaries s using (id)" if "summaries" in rel.have else ""}"""
    w = tantivy.Index(bm25_schema(), path=out).writer(heap_size=1_000_000_000, num_threads=4)
    n, t0 = 0, time.time()
    res = rel.con.sql(sql)
    reader = res.to_arrow_reader(50_000) if hasattr(res, "to_arrow_reader") else res.fetch_arrow_reader(50_000)
    for batch in reader:
        for pid, date, title, abs_, summ in zip(*(batch.column(i).to_pylist() for i in range(5))):
            doc = tantivy.Document(id=pid, date=date or "", title=title or "", abstract=abs_ or "", tldr=summ or "")
            if date and date[:4].isdigit():
                doc.add_unsigned("year", int(date[:4]))
            w.add_document(doc)
        n += batch.num_rows
        print(f"bm25: {n:,} papers, {time.time() - t0:.0f}s", flush=True)
    w.commit()
    w.wait_merging_threads()


def build_vectors(rel: Release):
    """SPECTER2 vectors as one float16 matrix on disk, with the id of each row."""
    mat, ids = os.path.join(rel.index, "specter2.f16"), os.path.join(rel.index, "specter2_ids.parquet")
    d = os.path.join(rel.data, "vectors_specter2")
    files = sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith(".parquet")) if os.path.isdir(d) \
        else [d + ".parquet"]
    n, t0 = 0, time.time()
    with open(mat + ".tmp", "wb") as fm, pq.ParquetWriter(ids, pa.schema([("id", pa.string()), ("row", pa.int64())])) as wi:
        for f in files:
            for b in pq.ParquetFile(f).iter_batches(batch_size=100_000, columns=["id", "vector"]):
                fm.write(b.column("vector").values.to_numpy(zero_copy_only=False).astype(np.float16).tobytes())
                wi.write_table(pa.table({"id": b.column("id"), "row": pa.array(range(n, n + b.num_rows), pa.int64())}))
                n += b.num_rows
            print(f"vectors: {n:,} rows, {time.time() - t0:.0f}s", flush=True)
    os.replace(mat + ".tmp", mat)


# ---------------------------------------------------------------- server

def server(rel: Release) -> FastMCP:
    mcp = FastMCP("tomesphere-offline", log_level="WARNING", instructions=(
        "Tomesphere snapshot v2026.08 (8.6M arXiv and biomedical papers), served from local files. Find papers with "
        "search_papers, then read them with get_paper, get_full_text, get_entities, citations and references."))
    ro = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
    bm25_path = os.path.join(rel.index, "bm25")
    bm25 = tantivy.Index.open(bm25_path) if os.path.isdir(bm25_path) else None
    mat_path = os.path.join(rel.index, "specter2.f16")

    @mcp.tool(annotations=ro)
    def search_papers(query: str, k: int = 10, year_min: int | None = None, year_max: int | None = None) -> str:
        """Search the 8.6M papers of the snapshot (arXiv and biomedical: PMC, bioRxiv, medRxiv, eLife,
        F1000Research) by keywords in title, abstract and summary (BM25). Quoted phrases are matched as phrases.
        Each hit has id, title, year and a one-sentence summary. k: number of results (default 10, max 25)."""
        if bm25 is None:
            raise LookupError(f"no search index in {rel.index}; run `python tomesphere_mcp.py build {rel.data}` first")
        phrases = re.findall(r'"([^"]+)"', query)
        words = [w for w in re.findall(r"[A-Za-z0-9]+", re.sub(r'"[^"]*"', " ", query)) if w.lower() not in STOP]
        qs = " ".join(['"' + " ".join(re.findall(r"[A-Za-z0-9]+", p)) + '"' for p in phrases] + words).strip()
        if not qs:
            raise LookupError("empty query")
        q, _ = bm25.parse_query_lenient(qs, ["title", "abstract", "tldr"], field_boosts={"title": 2.0})
        if year_min or year_max:
            yr = tantivy.Query.range_query(bm25.schema, "year", tantivy.FieldType.Unsigned, year_min or 0, year_max or 9999)
            q = tantivy.Query.boolean_query([(tantivy.Occur.Must, q), (tantivy.Occur.Must, yr)])
        searcher = bm25.searcher()
        hits = [searcher.doc(a) for _, a in searcher.search(q, max(1, min(int(k), 25))).hits]
        if not hits:
            return f"No papers found for: {query}"
        out = []
        for n, d in enumerate(hits, 1):
            tl = d["tldr"][0] if d["tldr"] and d["tldr"][0] else ""
            yr = f" ({d['date'][0][:4]})" if d["date"] and d["date"][0] else ""
            out.append(f"{n}. [{d['id'][0]}] {d['title'][0]}{yr}" + (f"\n   {tl[:260]}" if tl else ""))
        return "\n".join(out)

    @mcp.tool(annotations=ro)
    def get_paper(id: str) -> str:
        """A paper's metadata: title, authors, date, identifiers, license, abstract (where its license allows),
        summary, contribution and findings, citation count, and for arXiv papers code repositories, Hugging Face
        models and datasets, videos, venue and OpenReview decision and scores. Accepts an arXiv id (any version or
        URL), PMCID, PMID, DOI or OpenAlex id."""
        pid = rel.resolve(id)
        cols = ("id", "source", "title", "abstract", "authors", "date", "doi", "pmid", "pmcid", "arxiv_id",
                "openalex_id", "published_doi", "categories", "license", "citation_count", "is_retracted", "topic", "url")
        p = dict(zip(cols, rel.q(f"select {', '.join(cols)} from papers where id = ?", [pid])[0]))
        au = p["authors"] or []
        lines = [f"# {p['title']}", "",
                 f"id: {pid} · {p['source']} · {p['date'] or 'no date'}" + (" · RETRACTED" if p["is_retracted"] else ""),
                 "authors: " + ", ".join(au[:20]) + (f" and {len(au) - 20} more" if len(au) > 20 else "")]
        ids = [f"{k}: {p[k]}" for k in ("doi", "pmid", "pmcid", "arxiv_id", "openalex_id", "published_doi") if p[k]]
        lines += [" · ".join(ids), f"license: {p['license'] or 'none given'} · OpenAlex citations: {p['citation_count'] or 0}"]
        if p["topic"] or p["categories"]:
            lines.append("topic: " + " · ".join(x for x in (p["topic"], ", ".join(p["categories"] or [])) if x))
        lines.append(f"source page: {p['url']}")
        abstract = p["abstract"]
        if not abstract and "abstracts_nc" in rel.have:
            r = rel.q("select abstract, license from abstracts_nc where id = ?", [pid])
            abstract = f"{r[0][0]}\n({r[0][1]}: non-commercial use)" if r else None
        lines += ["", "## Abstract", abstract or "(not in the release: the paper's license does not allow it)"]
        if "summaries" in rel.have and (s := rel.q("select tldr, contribution, findings, paper_type, model from summaries where id = ?", [pid])):
            tldr, contrib, findings, ptype, model = s[0]
            lines += ["", f"## Summary ({model}, from title and abstract)", tldr, "", f"contribution: {contrib}"]
            lines += [f"- {f}" for f in findings or []] + ([f"paper type: {ptype}"] if ptype else [])
        if "arxiv_pwc" in rel.have and (r := rel.q("select github_repos, tasks, methods from arxiv_pwc where id = ?", [pid])):
            repos, tasks, methods = r[0]
            lines += ["", "## Code (Papers with Code, CC BY-SA 4.0)"]
            lines += [f"- {g['url']}" + (" (official)" if g["is_official"] else "") + (f" · {g['framework']}" if g["framework"] else "") for g in repos[:10]]
            lines += [f"tasks: {', '.join(tasks[:15])}"] if tasks else []
            lines += [f"methods: {', '.join(methods[:15])}"] if methods else []
        if "arxiv_links" in rel.have and (r := rel.q("select hf_models, hf_datasets, hf_spaces, videos, venue, venue_year from arxiv_links where id = ?", [pid])):
            models, dsets, spaces, videos, venue, vyear = r[0]
            lines += ["", "## Links"]
            for name, xs in (("Hugging Face models", models), ("Hugging Face datasets", dsets), ("Hugging Face Spaces", spaces)):
                if xs:
                    lines.append(f"{name}: " + ", ".join(x["id"] for x in xs[:10]))
            lines += [f"video: {v['title'] or v['url']} {v['url']}" for v in (videos or [])[:5]]
            lines += [f"venue (DBLP): {venue} {vyear or ''}".rstrip()] if venue else []
        if "arxiv_reviews" in rel.have and (r := rel.q("select decision, reviews from arxiv_reviews where id = ?", [pid])):
            decision, reviews = r[0]
            ratings = ", ".join(f"{x['rating']:g}" for x in reviews if x["rating"] is not None)
            lines += ["", "## OpenReview (CC BY 4.0)", f"decision: {decision or 'unknown'}"] + ([f"ratings: {ratings}"] if ratings else [])
        return "\n".join(lines)

    @mcp.tool(annotations=ro)
    def similar_papers(id: str, k: int = 10) -> str:
        """Papers closest to the given paper by SPECTER2 embedding of title and abstract (scientific-citation
        training). k: number of neighbours (default 10, max 25)."""
        pid = rel.resolve(id)
        if not os.path.exists(mat_path):
            raise LookupError(f"no vector matrix in {rel.index}; download vectors_specter2 and run build")
        ids_path = os.path.join(rel.index, "specter2_ids.parquet")
        r = rel.q(f"select row from read_parquet('{ids_path}') where id = ?", [pid])
        if not r:
            return f"{pid} has no SPECTER2 vector (no title and abstract to embed)"
        m = np.memmap(mat_path, dtype=np.float16, mode="r").reshape(-1, DIM)
        v = m[r[0][0]].astype(np.float32)
        k = max(1, min(int(k), 25))
        best_s, best_i = np.empty(0, np.float32), np.empty(0, np.int64)
        for s in range(0, len(m), 131_072):
            sc = m[s:s + 131_072].astype(np.float32) @ v
            top = np.argpartition(-sc, min(k + 1, len(sc) - 1))[:k + 1]
            best_s, best_i = np.concatenate([best_s, sc[top]]), np.concatenate([best_i, top + s])
        order = best_i[np.argsort(-best_s)]
        rows = [int(x) for x in order if x != r[0][0]][:k]
        idmap = dict(rel.q(f"select row, id from read_parquet('{ids_path}') where list_contains($1, row)", [rows]))
        sims = dict(zip(best_i.tolist(), best_s.tolist()))
        ids = [idmap[x] for x in rows]
        return f"Papers similar to {pid}:\n" + hit_lines(rel, ids, {idmap[x]: f"similarity {sims[x]:.3f}" for x in rows})

    def edges(pid: str, col: str, other: str, k: int) -> tuple[list[str], int]:
        rel.need("citations")
        total = rel.q(f"select count(*) from citations where {col} = ?", [pid])[0][0]
        ids = [x[0] for x in rel.q(f"""select c.{other} from citations c left join papers p on p.id = c.{other}
                                         where c.{col} = ? order by p.citation_count desc nulls last, c.{other} limit ?""",
                                    [pid, max(1, min(int(k), 100))])]
        return ids, total

    @mcp.tool(annotations=ro)
    def citations(id: str, k: int = 25) -> str:
        """Papers in the snapshot that cite the given paper, most cited first. Edges come from OpenAlex and from
        the parsed reference lists of the papers. k: max citing papers (default 25, max 100)."""
        pid = rel.resolve(id)
        ids, total = edges(pid, "cited_id", "citing_id", k)
        if not ids:
            return f"No papers in the snapshot cite {pid}."
        return f"{total:,} papers in the snapshot cite {pid}; the {len(ids)} most cited:\n" + hit_lines(rel, ids)

    @mcp.tool(annotations=ro)
    def references(id: str, k: int = 25) -> str:
        """Papers in the snapshot that the given paper cites (its bibliography within the snapshot), most cited
        first, and how many of its references are outside the snapshot. k: max references (default 25, max 100)."""
        pid = rel.resolve(id)
        ids, total = edges(pid, "citing_id", "cited_id", k)
        ext = ""
        if "citations_external" in rel.have:
            n = rel.q("select count(*) from citations_external where citing_id = ?", [pid])[0][0]
            ext = f" (and {n:,} outside the snapshot)" if n else ""
        if not ids:
            return f"{pid} cites no papers in the snapshot{ext}."
        return f"{pid} cites {total:,} papers in the snapshot{ext}; the {len(ids)} most cited:\n" + hit_lines(rel, ids)

    def text_row(pid: str, cols: str):
        tables = [t for t in (("fulltext_arxiv",) if ARXIV.match(pid) else ("fulltext", "fulltext_nc")) if t in rel.have]
        if not tables:
            raise LookupError("no full-text tables found; download fulltext, fulltext_nc or fulltext_arxiv")
        for t in tables:
            extra = ", text_source" if t == "fulltext_arxiv" else ", null"
            if r := rel.q(f"select {cols}{extra} from {t} where id = ?", [pid]):
                return t, r[0]
        return None, None

    @mcp.tool(annotations=ro)
    def get_full_text(id: str, max_chars: int = 24000, offset: int = 0) -> str:
        """A paper's body as Markdown (sections, inline tables, figure captions), for questions the abstract
        cannot answer. Only papers under a Creative Commons or public-domain license have full text. Accepts an arXiv
        id, PMCID, DOI or other id. max_chars: cut the text after this many characters (default 24000). offset: start
        this many characters in, to read past an earlier cut (default 0)."""
        pid = rel.resolve(id)
        t, r = text_row(pid, "title, license, body_md")
        if not r:
            return f"No full text for {pid} in the release (its license does not allow redistribution). Use get_paper."
        title, lic, body, src = r
        note = {"fulltext_nc": " (non-commercial use)",
                "fulltext_arxiv": " (text from ar5iv, C-UDA: computational use only)" if src == "ar5iv" else ""}.get(t, "")
        text = f"# {title}\n\nid: {pid} · license: {lic}{note}\n\n{body or ''}"
        return page(text, max_chars, offset)

    @mcp.tool(annotations=ro)
    def get_figures(id: str) -> str:
        """Labels and captions of a paper's figures (the release has no image files). Most biomedical papers have
        figures; arXiv papers often do not. Accepts an arXiv id, PMCID, DOI or other id."""
        pid = rel.resolve(id)
        _, r = text_row(pid, "figures")
        figs = [f for f in ((r[0] if r else None) or []) if f["label"] or f["caption"]]
        if not figs:
            return f"No figures for {pid} in the release."
        return f"{len(figs)} figures of {pid}:\n" + "\n".join(
            f"{n}. {f['label'] or ''} {(f['caption'] or '')[:300]}".rstrip() for n, f in enumerate(figs, 1))

    @mcp.tool(annotations=ro)
    def get_entities(id: str) -> str:
        """Biomedical entities linked to a paper: genes, proteins, chemicals, diseases and species named in the
        abstract (linked to NCBI Gene, PubChem, MONDO, NCBI Taxonomy), PubTator3 annotations of the full text, and
        clinical trials, PDB entries and other records cited in the text. Accepts a PMCID, DOI or other id."""
        pid = rel.resolve(id)
        out = []
        if "entities_llm" in rel.have:
            rows = rel.q("""select type, list(mention || ' [' || concept_id || coalesce(', ' || organism, '') || ']' order by mention)
                            from entities_llm where id = ? group by type order by type""", [pid])
            if rows:
                out += ["## From the abstract (language model, linked by exact match)"]
                out += [f"{t} ({len(xs)}): {', '.join(xs[:25])}" for t, xs in rows]
        if "entities_pubtator" in rel.have:
            rows = rel.q("""select type, list(concept_id || coalesce(' (' || array_to_string(mentions[:3], ', ') || ')', '') order by concept_id)
                            from entities_pubtator where id = ? group by type order by type""", [pid])
            if rows:
                out += ["## PubTator3 (full text)"] + [f"{t} ({len(xs)}): {', '.join(xs[:25])}" for t, xs in rows]
        if "links" in rel.have:
            rows = rel.q("select kind, list(target order by target) from links where id = ? group by kind order by kind", [pid])
            if rows:
                out += ["## Records cited in the text"] + [f"{t} ({len(xs)}): {', '.join(xs[:25])}" for t, xs in rows]
        return f"Entities of {pid}:\n" + "\n".join(out) if out else f"No linked entities for {pid}."

    return mcp


def main():
    if len(sys.argv) < 3 or sys.argv[1] not in ("build", "serve"):
        sys.exit(__doc__)
    rel = Release(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    if sys.argv[1] == "build":
        build(rel)
    else:
        server(rel).run()


if __name__ == "__main__":
    main()
