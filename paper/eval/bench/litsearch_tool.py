"""LitSearch (Ajith et al., 2024), search tool alone: no language model.

For each of the 597 queries, call the MCP search_papers tool (k=20) through the local tool
server, map the returned ids to Semantic Scholar corpus ids, and score recall@5 and
recall@20 against the gold corpus ids. Coverage: the gold papers that exist in Tomesphere
(found by their arXiv ID). Out: logs/litsearch_tool.jsonl, then a summary.

The live search API allows 60 requests a minute per IP and the MCP tool reports a refused
request as "No papers found", so queries are sent 1.4 s apart and an empty result is retried
once after a minute.

    .venv/bin/python -I litsearch_tool.py
    QUERIES=rewritten.json OUT=logs/other.jsonl .venv/bin/python -I litsearch_tool.py   # send other query strings
"""
import json
import os
import re
import statistics as st
import time
import urllib.error
import urllib.request

from datasets import load_dataset

TOOL_URL = "http://127.0.0.1:7900"
S2 = "https://api.semanticscholar.org/graph/v1/paper/batch"


def post(url: str, body: dict, params: str = "") -> object:
    for attempt in range(8):
        req = urllib.request.Request(url + params, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 and e.code < 500:
                raise
        time.sleep(2 ** attempt)
    raise RuntimeError(f"gave up on {url}")


def tool(name: str, args: dict) -> str:
    d = post(f"{TOOL_URL}/call", {"name": name, "arguments": args})
    return "\n".join(x.get("text", "") for x in d.get("content", []))


def s2_id(pid: str) -> str | None:
    if m := re.fullmatch(r"(?i:pmc)?(\d+)", pid):
        return f"PMCID:{m.group(1)}"
    if pid.startswith("10."):
        return f"DOI:{pid}"
    if re.fullmatch(r"(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Z]{2})?/\d{7})(v\d+)?", pid, re.I):
        return "ARXIV:" + re.sub(r"v\d+$", "", pid)
    return None


def s2_batch(ids: list[str], fields: str) -> list:
    out = []
    for i in range(0, len(ids), 400):
        out += post(S2, {"ids": ids[i:i + 400]}, f"?fields={fields}")
        time.sleep(1)
    return out


def main() -> None:
    qs = list(load_dataset("princeton-nlp/LitSearch", "query", split="full"))
    sent = json.load(open(os.environ["QUERIES"])) if os.environ.get("QUERIES") else [q["query"] for q in qs]
    rows = []
    for i, q in enumerate(qs):
        text = tool("search_papers", {"query": sent[i], "k": 20})
        if text.startswith(("No papers found", "Tomesphere could not answer")):
            time.sleep(61)
            text = tool("search_papers", {"query": sent[i], "k": 20})
        got = re.findall(r"^\s*- \[([^\]]+)\]", text, re.M)
        rows.append({"i": i, "query_set": q["query_set"], "specificity": q["specificity"],
                     "gold": [str(c) for c in q["corpusids"]], "got": got, "empty": not got})
        time.sleep(1.4)
        if i % 100 == 0:
            print(i, flush=True)

    # Returned ids -> corpus ids.
    uniq = sorted({g for r in rows for g in r["got"] if s2_id(g)})
    hits = s2_batch([s2_id(u) for u in uniq], "corpusId")
    to_corpus = {u: str(h["corpusId"]) for u, h in zip(uniq, hits) if h and h.get("corpusId")}

    # Gold corpus ids -> arXiv ids -> present in Tomesphere?
    gold = sorted({g for r in rows for g in r["gold"]})
    ext = s2_batch([f"CorpusId:{g}" for g in gold], "externalIds")
    gold_arxiv = {g: (h or {}).get("externalIds", {}).get("ArXiv") for g, h in zip(gold, ext)}
    present = {}
    for g, ax in gold_arxiv.items():
        present[g] = bool(ax) and "not found" not in tool("get_paper", {"id": ax}).lower()[:200]
        time.sleep(1.1)

    with open(os.environ.get("OUT", "logs/litsearch_tool.jsonl"), "w") as f:
        for r in rows:
            ranked = [to_corpus.get(g) for g in r["got"]]
            r["got_corpus"] = ranked
            for k in (5, 20):
                top = {c for c in ranked[:k] if c}
                r[f"r{k}"] = len(top & set(r["gold"])) / len(r["gold"])
            r["covered"] = all(present.get(g) for g in r["gold"])
            f.write(json.dumps(r) + "\n")

    cov = [r for r in rows if r["covered"]]
    print(f"\nqueries with no results after retry: {sum(r['empty'] for r in rows)}")
    print(f"{len(rows)} queries; gold papers in Tomesphere: {sum(present.values())}/{len(present)}; "
          f"queries with all gold papers covered: {len(cov)}")
    for name, rs in (("all", rows), ("covered", cov)):
        print(f"{name:8} recall@5 {st.mean(r['r5'] for r in rs):.3f}  recall@20 {st.mean(r['r20'] for r in rs):.3f}  (n={len(rs)})")
    for qset in sorted({r["query_set"] for r in rows}):
        rs = [r for r in rows if r["query_set"] == qset]
        print(f"  {qset:14} recall@20 {st.mean(r['r20'] for r in rs):.3f} (n={len(rs)})")


if __name__ == "__main__":
    main()
