"""Search alone, without an agent: how well does each retriever find TomeBench's answers among the window's papers?
(written 2026-11-27). For every question the query is what an agent would search first: the registry record's
description, the two cited titles, or the reading question. Each retriever returns its top 100 window papers.

  BM25 title/abstract   the release's search_papers index (title x2, abstract, summary), year filter, then the
                        window's dates
  BM25 full text        the release's full-text index (body, tables, figure legends of the 5.79M papers with text),
                        date filter inside the query
  full-text tool        the two interleaved, as the agents' search_papers returns them (offline_toolserver.py)
  SPECTER2, bge-m3      cosine to the release's title-and-abstract vectors; queries embedded here with the same models
  hybrid                reciprocal rank fusion (k = 60) of BM25 title/abstract and bge-m3, and of those two with BM25
                        full text
  + cross-encoder       bge-reranker-v2-m3 re-orders a hybrid's top 100, reading the title and abstract (or summary)

Recall@25 (one search_papers call returns 25), recall@100 and nDCG@10 per family, and a paired sign-flip p against
BM25 title/abstract on recall@25, then against the strongest retriever without full text. Rankings are kept in
logs/diag/retrieval_runs.json.gz; with --score the script only re-scores them. Also writes ../tables/retrieval.tex.

    .venv/bin/python -u tomebench/retrieval_eval.py | tee logs/diag/retrieval_eval.txt
"""
import gzip
import json
import os
import re
import sys
import time

import duckdb
import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST  # noqa: E402
from report import BENCH, DATA, cite_gold, collection, gold_v3, paired_p  # noqa: E402

REL = os.path.abspath(os.path.join(BENCH, "../../release"))
sys.path.insert(0, os.path.join(REL, "kit"))
import tomesphere_mcp as tm  # noqa: E402

RUNS = os.path.join(BENCH, "logs", "diag", "retrieval_runs.json.gz")
OUT = os.path.join(BENCH, "..", "tables", "retrieval.tex")
LO, HI, TOP = "2026-01-01", "2026-05-31", 100
BASE = "BM25 title/abstract"


def questions() -> list[dict]:
    reg, cg = gold_v3(), cite_gold()
    out = []
    for fam in ("registry", "cite", "read"):
        for line in open(f"{DATA}/{fam}.jsonl"):
            r = json.loads(line)
            if fam == "registry" and r["id"] not in reg:
                continue
            q = r["question"]
            if fam == "registry":
                m = re.search(r"that cite (?:the )?(.+?)\s*A paper counts", q, re.S)
                q = m.group(1) if m else q
            elif fam == "cite":
                q = " ".join(re.findall(r'"([^"]+)"', q))
            gold = reg[r["id"]] if fam == "registry" else cg.get(r["id"], r["gold"]) if fam == "cite" else r["gold"]
            out.append({"id": r["id"], "family": fam, "domain": r.get("domain") or "bio", "query": q.replace('"', " "),
                        "gold": sorted(gold)})
    return out


def words(q: str) -> str:
    return " ".join(w for w in re.findall(r"[A-Za-z0-9]+", q) if w.lower() not in tm.STOP)


def bm25_ta(qs: list[str], win: set) -> list[list[str]]:
    idx = tm.tantivy.Index.open(os.path.join(REL, "offline_index", "bm25"))
    s, out = idx.searcher(), []
    yr = tm.tantivy.Query.range_query(idx.schema, "year", tm.tantivy.FieldType.Unsigned, 2026, 2026)
    for q in qs:
        p, _ = idx.parse_query_lenient(words(q), ["title", "abstract", "tldr"], field_boosts={"title": 2.0})
        hits = s.search(tm.tantivy.Query.boolean_query([(tm.tantivy.Occur.Must, p), (tm.tantivy.Occur.Must, yr)]), 400).hits
        out.append([i for i in (s.doc(a)["id"][0] for _, a in hits) if i in win][:TOP])
    return out


def bm25_ft(qs: list[str], win: set) -> list[list[str]]:
    idx = tm.tantivy.Index.open(os.path.join(REL, "offline_index", "bm25_fulltext"))
    s, out = idx.searcher(), []
    rq, _ = idx.parse_query_lenient(f"date:[{LO} TO {HI}]", ["date"])
    for q in qs:
        p, _ = idx.parse_query_lenient(words(q), ["body"])
        hits = s.search(tm.tantivy.Query.boolean_query([(tm.tantivy.Occur.Must, p), (tm.tantivy.Occur.Must, rq)]), 200).hits
        out.append([i for i in (s.doc(a)["id"][0] for _, a in hits) if i in win][:TOP])
    return out


def interleave(a: list[str], b: list[str]) -> list[str]:
    out = []
    for pair in zip(a + [None] * len(b), b + [None] * len(a)):
        for i in pair:
            if i and i not in out:
                out.append(i)
    return out[:TOP]


def rrf(*lists: list[str], k: int = 60) -> list[str]:
    sc = {}
    for lst in lists:
        for r, i in enumerate(lst):
            sc[i] = sc.get(i, 0.0) + 1.0 / (k + r + 1)
    return sorted(sc, key=lambda i: -sc[i])[:TOP]


def dense(name: str, qs: list[str], win: set) -> list[list[str]]:
    from sentence_transformers import SentenceTransformer
    if name == "bge-m3":
        ids = [line.rstrip("\n") for line in open(os.path.join(BENCH, "data", "m3", "ids.txt"))]
        mat = np.load(os.path.join(BENCH, "data", "m3", "vectors.npy"), mmap_mode="r")
        model = "BAAI/bge-m3"
    else:
        t = pq.read_table(os.path.join(REL, "offline_index", "specter2_ids.parquet"))
        ids = [None] * t.num_rows
        for i, r in zip(t["id"].to_pylist(), t["row"].to_pylist()):
            ids[r] = i
        mat = np.memmap(os.path.join(REL, "offline_index", "specter2.f16"), dtype=np.float16, mode="r").reshape(-1, 768)
        model = "allenai/specter2_base"
    rows = np.array([r for r, i in enumerate(ids) if i in win])
    names = [ids[r] for r in rows]
    m = np.asarray(mat[rows], dtype=np.float32)
    m /= np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-12)
    enc = SentenceTransformer(model, device="mps")
    qv = enc.encode(qs, batch_size=16, normalize_embeddings=True, convert_to_numpy=True).astype(np.float32)
    out = []
    for v in qv:
        s = m @ v
        top = np.argpartition(-s, TOP)[:TOP]
        out.append([names[j] for j in top[np.argsort(-s[top])]])
    print(f"  {name}: {len(names)} window papers with vectors", flush=True)
    return out


def doc_texts(ids: set) -> dict:
    c = duckdb.connect()
    c.execute("create temp table w(id varchar)")
    c.executemany("insert into w values (?)", [[i] for i in ids])
    rows = c.sql(f"""select p.id, p.title, coalesce(p.abstract, n.abstract, s.tldr, '') from w
                     join read_parquet('{DIST}/papers/*.parquet') p using (id)
                     left join read_parquet('{DIST}/abstracts_nc/*.parquet') n using (id)
                     left join (select id, any_value(tldr) tldr from read_parquet('{DIST}/summaries/*.parquet')
                                group by id) s using (id)""").fetchall()
    return {i: f"{t or ''}. {a}"[:2000] for i, t, a in rows}


def rerank(qs: list[str], cands: list[list[str]], texts: dict) -> list[list[str]]:
    from sentence_transformers import CrossEncoder
    ce = CrossEncoder("BAAI/bge-reranker-v2-m3", max_length=512, device="mps")
    out = []
    for n, (q, c) in enumerate(zip(qs, cands)):
        s = ce.predict([(q, texts.get(i, i)) for i in c], batch_size=32)
        out.append([c[j] for j in np.argsort(-np.asarray(s))])
        if n % 100 == 0:
            print(f"    reranked {n}/{len(qs)}", flush=True)
    return out


def build(qs: list[dict]) -> dict:
    win, text = collection(), [q["query"] for q in qs]
    runs, t0 = {}, time.time()
    runs[BASE] = bm25_ta(text, win)
    runs["BM25 full text"] = bm25_ft(text, win)
    runs["full-text tool (both, interleaved)"] = [interleave(a, b) for a, b in zip(runs[BASE], runs["BM25 full text"])]
    print(f"  BM25 done in {time.time() - t0:.0f}s", flush=True)
    runs["SPECTER2"] = dense("SPECTER2", text, win)
    runs["bge-m3"] = dense("bge-m3", text, win)
    runs["hybrid: BM25 title/abstract + bge-m3"] = [rrf(a, b) for a, b in zip(runs[BASE], runs["bge-m3"])]
    runs["hybrid: + BM25 full text"] = [rrf(a, b, c) for a, b, c in
                                         zip(runs[BASE], runs["BM25 full text"], runs["bge-m3"])]
    texts = doc_texts({i for k in ("hybrid: BM25 title/abstract + bge-m3", "hybrid: + BM25 full text") for r in runs[k]
                       for i in r})
    for k in ("hybrid: BM25 title/abstract + bge-m3", "hybrid: + BM25 full text"):
        runs[k + ", cross-encoder"] = rerank(text, runs[k], texts)
    return {"questions": qs, "runs": runs}


def ndcg10(rank: list[str], gold: set) -> float:
    dcg = sum(1 / np.log2(i + 2) for i, p in enumerate(rank[:10]) if p in gold)
    return dcg / sum(1 / np.log2(i + 2) for i in range(min(10, len(gold))))


def score(d: dict):
    qs, runs = d["questions"], d["runs"]
    for fam in ("registry", "cite", "read"):
        for dom in ((None,) if fam == "registry" else (None, "bio", "arxiv")):
            sel = [n for n, q in enumerate(qs) if q["family"] == fam and (dom is None or q["domain"] == dom)]
            base = [len(set(runs[BASE][n][:25]) & set(qs[n]["gold"])) / len(qs[n]["gold"]) for n in sel]
            print(f"\n{fam}{'' if dom is None else ', ' + dom} ({len(sel)} questions)   R@25   R@100  nDCG@10  p(R@25 vs {BASE})")
            for name, r in runs.items():
                r25 = [len(set(r[n][:25]) & set(qs[n]["gold"])) / len(qs[n]["gold"]) for n in sel]
                r100 = [len(set(r[n][:100]) & set(qs[n]["gold"])) / len(qs[n]["gold"]) for n in sel]
                nd = [ndcg10(r[n], set(qs[n]["gold"])) for n in sel]
                p = "" if name == BASE else f"{paired_p(r25, base):.4f}"
                print(f"  {name:44}{np.mean(r25):6.3f}{np.mean(r100):8.3f}{np.mean(nd):8.3f}  {p}", flush=True)


# Table rows: (label, run); None draws a rule between retrievers over titles and abstracts and those over full text.
TABLE = [("BM25", BASE), ("SPECTER2", "SPECTER2"), ("bge-m3", "bge-m3"),
         ("RRF: BM25, bge-m3", "hybrid: BM25 title/abstract + bge-m3"),
         ("\\quad + cross-encoder", "hybrid: BM25 title/abstract + bge-m3, cross-encoder"), None,
         ("BM25, full text", "BM25 full text"), ("both BM25 (our tool)", "full-text tool (both, interleaved)"),
         ("RRF: both BM25, bge-m3", "hybrid: + BM25 full text"),
         ("\\quad + cross-encoder", "hybrid: + BM25 full text, cross-encoder"), None,
         # Semantic Scholar's API (tomebench/s2_retrieval.py), papers outside the window dropped as above
         ("S2 search", "S2 search, window only"), ("S2 snippet search", "S2 snippet search, window only")]
PAIRS = {"registry": [("BM25 full text", "SPECTER2"), ("BM25 full text", "full-text tool (both, interleaved)"),
                      ("hybrid: + BM25 full text", "hybrid: + BM25 full text, cross-encoder"),
                      ("BM25 full text", "S2 snippet search, window only"),
                      ("full-text tool (both, interleaved)", "S2 snippet search, window only")],
         "cite": [("full-text tool (both, interleaved)", "hybrid: BM25 title/abstract + bge-m3, cross-encoder"),
                  ("full-text tool (both, interleaved)", "hybrid: + BM25 full text"),
                  ("full-text tool (both, interleaved)", "S2 snippet search, window only")]}


def recall(r: list[str], gold: list[str], k: int) -> float:
    return len(set(r[:k]) & set(gold)) / len(gold)


def table(d: dict):
    qs, runs = d["questions"], d["runs"]
    cols = [("registry", 25), ("registry", 100), ("cite", 25), ("cite", 100), ("read", 10)]
    val = {}
    for _, (fam, k) in [(None, c) for c in cols]:
        sel = [n for n, q in enumerate(qs) if q["family"] == fam]
        for row in TABLE:
            if row:
                r = runs[row[1]]
                v = [ndcg10(r[n], set(qs[n]["gold"])) if fam == "read" else recall(r[n], qs[n]["gold"], k) for n in sel]
                val[row[1], fam, k] = float(np.mean(v))
    best = {c: max(val[row[1], *c] for row in TABLE if row) for c in cols}
    lines = ["% Written by bench/tomebench/retrieval_eval.py; do not edit by hand.",
             "\\begin{tabular}{@{}l ccccc@{}}", "\\toprule",
             " & \\multicolumn{2}{c}{Registry} & \\multicolumn{2}{c}{Cite} & Read \\\\",
             "\\cmidrule(lr){2-3} \\cmidrule(lr){4-5} \\cmidrule(lr){6-6}",
             "Retriever & R@25 & R@100 & R@25 & R@100 & nDCG@10 \\\\", "\\midrule"]
    for row in TABLE:
        if row is None:
            lines.append("\\midrule")
            continue
        cells = []
        for c in cols:
            x = f"{val[row[1], *c]:.2f}".lstrip("0")
            cells.append(f"\\textbf{{{x}}}" if round(val[row[1], *c], 2) == round(best[c], 2) else x)
        lines.append(f"{row[0]} & " + " & ".join(cells) + " \\\\")
    lines += ["\\bottomrule", "\\end{tabular}"]
    with open(OUT, "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"\nwrote {os.path.relpath(OUT, BENCH)}")
    for fam, pairs in PAIRS.items():
        sel = [n for n, q in enumerate(qs) if q["family"] == fam]
        for a, b in pairs:
            for k in (25, 100):
                x, y = [recall(runs[a][n], qs[n]["gold"], k) for n in sel], [recall(runs[b][n], qs[n]["gold"], k) for n in sel]
                print(f"  {fam} R@{k}: {a} {np.mean(x):.3f} vs {b} {np.mean(y):.3f}  p={paired_p(x, y):.4f}")


def main():
    if "--score" not in sys.argv:
        d = build(questions())
        with gzip.open(RUNS, "wt") as f:
            json.dump(d, f)
    with gzip.open(RUNS, "rt") as f:
        d = json.load(f)
    score(d)
    table(d)


if __name__ == "__main__":
    main()
