"""Tool server for the benchmark agents over the offline snapshot: the eight tools of the released offline MCP server
(release/kit/tomesphere_mcp.py, called through FastMCP's own call_tool), with the HTTP interface of toolserver.ts.

    .venv/bin/python -u tomebench/offline_toolserver.py                    # :7910, the 8 released tools
    TOME_EXTRA=records OFFLINE_PORT=7911 .venv/bin/python -u tomebench/offline_toolserver.py   # + find_papers_citing_record

GET /tools -> tool specs; POST /call {name, arguments} -> {"content": [{"type": "text", "text": ...}]}
search_papers also accepts date_min/date_max (YYYY-MM-DD), as the agent harness sends them; the released tool filters
by year, so the dates are mapped to years and hits outside the dates are dropped here.
TOME_EXTRA=records adds a tool that lists the papers citing a trial, PDB, COD or Zenodo record (bench-only ablation;
not in the released server).
TOME_EXTRA=fulltext makes search_papers also search the full text (body, tables, figure legends) of the window papers
(index from tomebench/build_ft_index.py) and interleave those hits with the title/abstract/summary hits:

    TOME_EXTRA=fulltext OFFLINE_PORT=7912 .venv/bin/python -u tomebench/offline_toolserver.py
TOME_EXTRA=records,links_v2 makes the record tool also use the trial and PDB links found in the full text
(release/out/links_text.parquet, from release/text_links.py), which the released links table misses (bench only).
FT_INDEX picks another full-text index, e.g. the whole snapshot's (release/offline_index/bm25_fulltext, port 7913).
LINKS reads the links table from another file: release/dist/links became the corrected table on 2026-11-26, so a run
that must match the earlier runs uses the released one:

    LINKS=../../release/out/links_v1_released/data_0.parquet OFFLINE_PORT=7915 .venv/bin/python -u tomebench/offline_toolserver.py
NO_OFFSET=1 serves get_full_text as before 2026-11-29, when the find-all runs ran: no offset argument and no note on
where the text was cut (Claude's arXiv cite questions, rerun 2026-12-13 to match the other models' runs).
"""
import asyncio
import json
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REL = os.path.abspath(os.path.join(HERE, "../../../release"))
sys.path.insert(0, os.path.join(REL, "kit"))
import tomesphere_mcp as tm  # noqa: E402

PORT = int(os.environ.get("OFFLINE_PORT", 7910))
EXTRA = {x.strip() for x in os.environ.get("TOME_EXTRA", "").split(",") if x.strip()}
NO_OFFSET = os.environ.get("NO_OFFSET") == "1"
CUT_NOTE = re.compile(r"\n\n…\(cut at [\d,]+ of [\d,]+ characters; call again with offset=\d+ for the rest, or raise max_chars\)$")
rel = tm.Release(os.path.join(REL, "dist"), os.path.join(REL, "offline_index"))
if os.environ.get("LINKS"):
    rel.con.sql(f"create or replace view links as select * from read_parquet('{os.path.abspath(os.environ['LINKS'])}')")
mcp = tm.server(rel)
dates = {}  # id -> date, filled lazily for hits that need a date check
FT_INDEX = os.environ.get("FT_INDEX", os.path.join(HERE, "..", "data", "tomebench", "bm25_fulltext_window"))
FT = tm.tantivy.Index.open(FT_INDEX) if "fulltext" in EXTRA else None
FT_DESC = ("Search the 8.6M papers of the snapshot (arXiv and biomedical: PMC, bioRxiv, medRxiv, eLife, F1000Research) by "
           "keywords in title, abstract, summary and full text (body, tables, figure legends; BM25), so it also finds papers "
           "that mention an identifier, gene or method only in their text. Quoted phrases are matched as phrases. Each hit "
           "has id, title, year and a one-sentence summary. k: number of results (default 10, max 25).")

RECORD_TOOL = {
    "name": "find_papers_citing_record",
    "description": "Papers in the snapshot whose text cites a registry record: a ClinicalTrials.gov id (NCT01234567), a "
                   "PDB id (1ABC), a COD id or a Zenodo DOI. Optional date_min/date_max (YYYY-MM-DD) limit the papers' dates.",
    "inputSchema": {"type": "object", "properties": {
        "record_id": {"type": "string", "description": "The record's identifier, e.g. NCT04368728 or 7K3G."},
        "date_min": {"type": "string", "description": "Earliest paper date, YYYY-MM-DD."},
        "date_max": {"type": "string", "description": "Latest paper date, YYYY-MM-DD."}},
        "required": ["record_id"]}}


ARG_HELP = {"query": "Search query (keywords; quote phrases).", "k": "Number of results.",
            "year_min": "Earliest publication year.", "year_max": "Latest publication year.",
            "id": "Paper id: arXiv id, PMCID, PMID, DOI or OpenAlex id.", "max_chars": "Cut the text after this many characters.",
            "offset": "Start this many characters in, to read past an earlier cut (default 0)."}


def specs() -> list[dict]:
    tools = asyncio.run(mcp.list_tools())
    out = []
    for t in tools:
        schema = json.loads(json.dumps(t.inputSchema))
        for k, p in (schema.get("properties") or {}).items():  # the agent harness needs a description per argument
            p.setdefault("description", ARG_HELP.get(k, k))
            p.pop("title", None)
            if "anyOf" in p:  # FastMCP writes Optional[int] as anyOf [int, null]
                p["type"] = next((x["type"] for x in p.pop("anyOf") if x.get("type") != "null"), "string")
                p.pop("default", None)
        if t.name == "search_papers":
            props = schema.setdefault("properties", {})
            props["date_min"] = {"type": "string", "description": "Earliest publication date, YYYY-MM-DD (inclusive)."}
            props["date_max"] = {"type": "string", "description": "Latest publication date, YYYY-MM-DD (inclusive)."}
        desc = FT_DESC if t.name == "search_papers" and FT else t.description
        if NO_OFFSET and t.name == "get_full_text":
            schema["properties"].pop("offset", None)
            desc = re.sub(r"\s*offset: start\s+this many characters in, to read past an earlier cut \(default 0\)\.", "", desc)
        out.append({"name": t.name, "description": desc, "inputSchema": schema})
    return out + ([RECORD_TOOL] if "records" in EXTRA else [])


def text_of(result) -> str:
    blocks = result[0] if isinstance(result, tuple) else result
    return "\n".join(getattr(b, "text", "") for b in blocks)


def date_of(pid: str) -> str:
    if pid not in dates:
        r = rel.q("select date from papers where id = ?", [pid])
        dates[pid] = (r[0][0] or "") if r else ""
    return dates[pid]


def search(args: dict) -> str:
    dmin, dmax = args.pop("date_min", None), args.pop("date_max", None)
    if dmin:
        args["year_min"] = max(int(args.get("year_min") or 0), int(str(dmin)[:4]))
    if dmax:
        args["year_max"] = min(int(args.get("year_max") or 9999), int(str(dmax)[:4]))
    want = max(1, min(int(args.get("k") or 10), 25))
    if dmin or dmax:
        args["k"] = 25  # fetch more, then drop hits outside the exact dates
    text = text_of(asyncio.run(mcp.call_tool("search_papers", args)))
    if not (dmin or dmax):
        return fulltext_merge(str(args.get("query") or ""), re.findall(r"(?m)^\d+\. \[([^\]]+)\]", text), want, None, None) \
            if FT else text
    hits = re.split(r"(?m)^(?=\d+\. \[)", text)
    kept = []
    for h in hits:
        m = re.match(r"\d+\. \[([^\]]+)\]", h)
        if not m:
            continue
        d = date_of(m.group(1))
        if d and ((dmin and d < str(dmin)) or (dmax and d > str(dmax))):
            continue
        kept.append(re.sub(r"^\d+\. ", "", h.rstrip("\n")))
    if FT:
        return fulltext_merge(str(args.get("query") or ""), [re.match(r"\[([^\]]+)\]", h).group(1) for h in kept],
                              want, dmin, dmax)
    if not kept:
        return f"No papers found for: {args.get('query')} (in the dates given)"
    return "\n".join(f"{n}. {h}" for n, h in enumerate(kept[:want], 1))


def fulltext_merge(query: str, main: list[str], want: int, dmin, dmax) -> str:
    """Interleave the title/abstract/summary hits with full-text hits (same query parsing as the released tool)."""
    phrases = re.findall(r'"([^"]+)"', query)
    words = [w for w in re.findall(r"[A-Za-z0-9]+", re.sub(r'"[^"]*"', " ", query)) if w.lower() not in tm.STOP]
    qs = " ".join(['"' + " ".join(re.findall(r"[A-Za-z0-9]+", p)) + '"' for p in phrases] + words).strip()
    body = []
    if qs:
        q, _ = FT.parse_query_lenient(qs, ["body"])
        if dmin or dmax:  # filter inside the search, so older papers cannot crowd the window out of the top hits
            rq, _ = FT.parse_query_lenient(f"date:[{dmin or '0000-01-01'} TO {dmax or '9999-12-31'}]", ["date"])
            q = tm.tantivy.Query.boolean_query([(tm.tantivy.Occur.Must, q), (tm.tantivy.Occur.Must, rq)])
        s = FT.searcher()
        for _, a in s.search(q, 50).hits:
            d = s.doc(a)
            date = d["date"][0] if d["date"] else ""
            if not (date and ((dmin and date < str(dmin)) or (dmax and date > str(dmax)))):
                body.append(d["id"][0])
    ids = []
    for pair in zip(main + [None] * len(body), body + [None] * len(main)):
        for i in pair:
            if i and i not in ids:
                ids.append(i)
    if not ids:
        return f"No papers found for: {query} (in the dates given)"
    return tm.hit_lines(rel, ids[:want])


if "links_v2" in EXTRA:
    rel.con.sql(f"""create view links_v2 as select id, target from links union
                    select id, target from read_parquet('{os.path.join(REL, "out", "links_text.parquet")}')""")


def records(args: dict) -> str:
    rid = str(args["record_id"]).strip()
    rid = rid.upper() if re.match(r"(?i)^(nct\d+|\d[a-z0-9]{3})$", rid) else rid
    table = "links_v2" if "links_v2" in EXTRA else "links"
    rows = rel.q(f"""select l.id, p.date from {table} l join papers p using (id) where l.target = ?
                    and (? is null or p.date >= ?) and (? is null or p.date <= ?) order by p.date, l.id""",
                 [rid, args.get("date_min"), args.get("date_min"), args.get("date_max"), args.get("date_max")])
    if not rows:
        return f"No papers in the snapshot cite {rid} (in the dates given)."
    ids = list(dict.fromkeys(r[0] for r in rows))[:100]
    return f"{len(ids)} papers cite {rid}:\n" + tm.hit_lines(rel, ids)


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, code: int = 200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(SPECS) if self.path == "/tools" else self._send({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/call":
            return self._send({"error": "not found"}, 404)
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        name, args = str(body.get("name")), dict(body.get("arguments") or {})
        try:
            if name == "search_papers":
                text = search(args)
            elif name == "find_papers_citing_record" and "records" in EXTRA:
                text = records(args)
            elif name in NAMES:
                if NO_OFFSET and name == "get_full_text":
                    args.pop("offset", None)
                text = text_of(asyncio.run(mcp.call_tool(name, args)))
                if NO_OFFSET and name == "get_full_text":
                    text = CUT_NOTE.sub("", text)
            else:
                raise ValueError(f"unknown tool {name}")
            self._send({"content": [{"type": "text", "text": text}]})
        except Exception as e:  # same shape as toolserver.ts errors
            self._send({"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})

    def log_message(self, *args):
        pass


SPECS = specs()
NAMES = {s["name"] for s in SPECS}

if __name__ == "__main__":
    print(f"offline toolserver on :{PORT} ({', '.join(sorted(NAMES))})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
