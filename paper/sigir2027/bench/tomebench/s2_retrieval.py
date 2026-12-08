"""Semantic Scholar's free API as two more retrievers for the search-alone comparison (written 2026-11-27): its
relevance search (/paper/search, titles and abstracts) and its snippet search (/snippet/search, passages of full
text), each given the same query as the retrievers in retrieval_eval.py and the window as publicationDateOrYear.
Relevance search returns no papers for most of these queries, so it falls back to the query's first 8, 6 and 4
content words until it has ranked 100 papers.
Without a key every caller shares one pool, which refuses most requests (HTTP 429), so each request is retried, with
exponential backoff, until it is answered; with a key requests go one at a time, 1.2 s after the previous answer. Answers are appended to logs/diag/s2_retrieval_raw.jsonl and a rerun skips them. Questions go in a
fixed shuffled order, so a partial run is a random sample of all three families.

A result maps to its release paper by corpus id (the release's s2_corpusid, and a batch lookup of every gold paper)
or by its DOI, arXiv, PMC or PubMed id (looked up by corpus id for snippet results, which carry no other id).
Results outside the snapshot's window keep their rank, as an agent would see them; a second version of each run
("window only") drops them, since the retrievers over the snapshot never rank such papers.
With --score the script only maps and scores the answers so far, against the other retrievers on the same questions;
once every question is answered it adds the two runs to logs/diag/retrieval_runs.json.gz.

    S2_API_KEY=... .venv/bin/python -u tomebench/s2_retrieval.py | tee -a logs/diag/s2_retrieval.txt   (key optional)
"""
import gzip
import json
import os
import random
import re
import sys
import threading
import time

import duckdb
import httpx
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import DIST  # noqa: E402
from report import BENCH, collection, paired_p  # noqa: E402
from retrieval_eval import BASE, RUNS, ndcg10, recall, words  # noqa: E402
from tasks import ids, norm_id  # noqa: E402
from tome_agent import _s2_id  # noqa: E402

API = "https://api.semanticscholar.org/graph/v1"
RAW = os.path.join(BENCH, "logs", "diag", "s2_retrieval_raw.jsonl")
GOLD = os.path.join(BENCH, "logs", "diag", "s2_retrieval_gold.json")
CIDS = os.path.join(BENCH, "logs", "diag", "s2_retrieval_cids.json")
WINDOW = "2026-01-01:2026-05-31"
KINDS = {"S2 search": "search", "S2 snippet search": "snippet"}
KEY = os.environ.get("S2_API_KEY")  # a free personal key allows 1 request a second across all endpoints
lock, slot = threading.Lock(), threading.Lock()
last = [0.0]


def send(c: httpx.Client, method: str, path: str, **kw) -> httpx.Response:
    """One request at a time, 1.2 s after the previous answer: with a key, a request sent while another is still
    being answered is refused as over the rate."""
    if not KEY:
        return c.request(method, f"{API}/{path}", **kw)
    with slot:
        time.sleep(max(0.0, last[0] + 1.2 - time.time()))
        try:
            return c.request(method, f"{API}/{path}", headers={"x-api-key": KEY}, **kw)
        finally:
            last[0] = time.time()


def get(c: httpx.Client, path: str, params: dict) -> tuple[dict, int]:
    """GET until Semantic Scholar answers; returns the body and the number of refused attempts."""
    refused = 0
    while True:
        try:
            r = send(c, "GET", path, params=params)
        except httpx.HTTPError:
            time.sleep(5)
            continue
        if r.status_code == 200:
            return r.json(), refused
        if r.status_code not in (429, 500, 502, 503, 504):
            raise RuntimeError(f"{path} {r.status_code}: {r.text[:200]}")
        refused += 1
        backoff(refused)


def backoff(n: int):
    """Exponential backoff with jitter after the n-th refusal in a row (1, 2, 4 ... capped at 60 s)."""
    time.sleep(min(60.0, 2.0 ** (n - 1)) * (0.5 + random.random() / 2))


def query_text(q: str) -> str:
    return " ".join(re.findall(r"[A-Za-z0-9]+", q))  # the API takes plain words; hyphenated terms match nothing


def worker(kind: str, todo: list[dict]):
    with httpx.Client(timeout=60) as c:
        for n, q in enumerate(todo):
            t0 = time.time()
            if kind == "search":
                # Relevance search finds nothing for most of these queries (it seems to need every word), so it falls
                # back to the first 8, 6 and 4 content words until 100 papers are ranked; levels records each count.
                res, refused, levels, seen = [], 0, [], set()
                content = words(q["query"]).split()
                for n_words in (None, 8, 6, 4):
                    if len(res) >= 100 or (n_words and n_words >= len(content)):
                        continue
                    text = query_text(q["query"]) if n_words is None else " ".join(content[:n_words])
                    body, r = get(c, "paper/search", {"query": text, "limit": 100, "publicationDateOrYear": WINDOW,
                                                      "fields": "externalIds,publicationDate"})
                    refused += r
                    hits = [p.get("externalIds") or {} for p in body.get("data") or []]
                    levels.append([n_words or "all", len(hits)])
                    for h in hits:
                        if h.get("CorpusId") not in seen:
                            seen.add(h.get("CorpusId"))
                            res.append(h)
                res = res[:100]
            else:
                body, refused = get(c, "snippet/search", {"query": query_text(q["query"]), "limit": 300,
                                                          "publicationDateOrYear": WINDOW})
                res, levels = [{"CorpusId": (d.get("paper") or {}).get("corpusId")} for d in body.get("data") or []], []
            with lock, open(RAW, "a") as f:
                f.write(json.dumps({"id": q["id"], "kind": kind, "results": res, "levels": levels, "refused": refused,
                                    "seconds": round(time.time() - t0, 1)}) + "\n")
            if n % 20 == 0:
                print(f"  {kind}: {n + 1}/{len(todo)} answered, last took {time.time() - t0:.0f}s and {refused} refusals",
                      flush=True)


def answered() -> dict:
    out = {}
    if os.path.exists(RAW):
        for line in open(RAW):
            r = json.loads(line)
            out[r["id"], r["kind"]] = r
    return out


def gold_corpus(qs: list[dict]) -> dict:
    """gold release id -> {corpusId, publicationDate} from Semantic Scholar ("" when it does not have the paper)."""
    have = json.load(open(GOLD)) if os.path.exists(GOLD) else {}
    todo = sorted({g for q in qs for g in q["gold"]} - set(have))
    want = {g: _s2_id(g) for g in todo}
    for g in [g for g, s in want.items() if not s]:
        have[g] = ""
    keys = [g for g, s in want.items() if s]
    with httpx.Client(timeout=60) as c:
        for n in range(0, len(keys), 400):
            chunk = keys[n:n + 400]
            refused = 0
            while True:
                r = send(c, "POST", "paper/batch", params={"fields": "corpusId,publicationDate,year"},
                         json={"ids": [want[k] for k in chunk]})
                if r.status_code == 200:
                    break
                refused += 1
                backoff(refused)
            for k, hit in zip(chunk, r.json()):
                have[k] = {"corpus": str(hit["corpusId"]), "date": hit.get("publicationDate") or str(hit.get("year") or "")} \
                    if hit and hit.get("corpusId") else ""
            json.dump(have, open(GOLD, "w"))
    return have


def corpus_map(gold: dict) -> dict:
    """corpus id -> release id, for window papers with an s2_corpusid and for every gold paper."""
    c = duckdb.connect()
    c.execute("create temp table w(id varchar)")
    c.executemany("insert into w values (?)", [[i] for i in collection()])
    out = dict((str(s), i) for i, s in c.sql(f"""select id, s2_corpusid from w
        join read_parquet('{DIST}/papers/*.parquet') using (id) where s2_corpusid is not null""").fetchall())
    out.update({v["corpus"]: g for g, v in gold.items() if v})
    return out


def to_release(ext: dict, cmap: dict, idmap: dict) -> str:
    if (cid := str(ext.get("CorpusId") or "")) in cmap:
        return cmap[cid]
    for k, pre in (("DOI", ""), ("ArXiv", ""), ("PubMedCentral", "PMC"), ("PubMed", "pmid:")):
        if ext.get(k) and (rid := idmap.get(norm_id(pre + str(ext[k])))):
            return rid
    return f"s2:{cid}"


def snippet_ids(raw: dict, cmap: dict) -> dict:
    """corpus id -> external ids for the snippet results the corpus map lacks (snippet search returns corpus ids only)."""
    have = json.load(open(CIDS)) if os.path.exists(CIDS) else {}
    todo = sorted({str(e["CorpusId"]) for (_, k), r in raw.items() if k == "snippet" for e in r["results"]
                   if e.get("CorpusId")} - set(cmap) - set(have))
    with httpx.Client(timeout=120) as c:
        for n in range(0, len(todo), 500):
            chunk, refused = todo[n:n + 500], 0
            while True:
                r = send(c, "POST", "paper/batch", params={"fields": "externalIds"},
                         json={"ids": [f"CorpusId:{x}" for x in chunk]})
                if r.status_code == 200:
                    break
                refused += 1
                backoff(refused)
            for x, hit in zip(chunk, r.json()):
                have[x] = (hit or {}).get("externalIds") or {}
            json.dump(have, open(CIDS, "w"))
    return have


def runs_from(raw: dict, qs: list[dict]) -> dict:
    gold = gold_corpus(qs)
    cmap, idmap = corpus_map(gold), ids()
    ext_ids = snippet_ids(raw, cmap)
    out = {}
    for name, kind in KINDS.items():
        r, w = {}, {}
        for q in qs:
            if (q["id"], kind) in raw:
                rank = []
                for ext in raw[q["id"], kind]["results"]:
                    if kind == "snippet":
                        ext = ext_ids.get(str(ext.get("CorpusId")), {}) | ext
                    rid = to_release(ext, cmap, idmap)
                    if rid not in rank:
                        rank.append(rid)
                r[q["id"]] = rank[:100]
                w[q["id"]] = [i for i in rank if not i.startswith("s2:")][:100]
        out[name], out[name + ", window only"] = r, w
    with_date = [v for v in gold.values() if v]
    inwin = sum(1 for v in with_date if "2026-01-01" <= v["date"][:10] <= "2026-05-31" or v["date"] == "2026")
    print(f"gold papers: {len(gold)}; Semantic Scholar has {len(with_date)}, {inwin} of them dated in the window")
    return out


def score(d: dict, s2: dict):
    """Each Semantic Scholar run against every other retriever, on the questions that run has answered."""
    qs, runs = d["questions"], d["runs"]
    allr = {k: [s2[k].get(q["id"], []) for q in qs] for k in s2} | runs
    for k in s2:
        done = [n for n, q in enumerate(qs) if q["id"] in s2[k]]
        print(f"\n=== {k}: {len(done)} of {len(qs)} questions answered")
        for fam in ("registry", "cite", "read"):
            for dom in ((None,) if fam == "registry" else (None, "bio", "arxiv")):
                sel = [n for n in done if qs[n]["family"] == fam and (dom is None or qs[n]["domain"] == dom)]
                if not sel:
                    continue
                s = [recall(allr[k][n], qs[n]["gold"], 25) for n in sel]
                print(f"\n{fam}{'' if dom is None else ', ' + dom} ({len(sel)} questions)   R@25   R@100  nDCG@10  p(R@25 vs {k})")
                for name, r in allr.items():
                    if name in s2 and name != k:
                        continue
                    r25 = [recall(r[n], qs[n]["gold"], 25) for n in sel]
                    r100 = [recall(r[n], qs[n]["gold"], 100) for n in sel]
                    nd = [ndcg10(r[n], set(qs[n]["gold"])) for n in sel]
                    p = "" if name == k else f"{paired_p(r25, s):.4f}"
                    print(f"  {name:44}{np.mean(r25):6.3f}{np.mean(r100):8.3f}{np.mean(nd):8.3f}  {p}", flush=True)
    if all(q["id"] in s2[k] for k in s2 for q in qs):
        for k in s2:
            d["runs"][k] = allr[k]
        with gzip.open(RUNS, "wt") as f:
            json.dump(d, f)
        print(f"\nadded {', '.join(s2)} to {os.path.relpath(RUNS, BENCH)}")


def main():
    with gzip.open(RUNS, "rt") as f:
        d = json.load(f)
    qs = d["questions"]
    if "--score" not in sys.argv:
        order = list(qs)
        random.Random(0).shuffle(order)
        raw = answered()
        threads = [threading.Thread(target=worker, args=(k, [q for q in order if (q["id"], k) not in raw]))
                   for k in KINDS.values()]
        print(f"{time.strftime('%H:%M')} start: {len(raw)} answers already kept", flush=True)
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        print(f"{time.strftime('%H:%M')} all answered", flush=True)
    score(d, runs_from(answered(), qs))


if __name__ == "__main__":
    main()
