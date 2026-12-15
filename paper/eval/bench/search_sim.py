"""Offline copy of Tomesphere's agent search (/api/search?rich=1 with date_max), to test search
settings on the queries agents actually issued before changing the live code. It calls the
server's Meilisearch and semantic services through an SSH tunnel and redoes the fusion here.

    ssh -N -L 17700:127.0.0.1:7700 -L 17800:127.0.0.1:7800 <box> &
    MEILI_ENV=<file with MEILI_SEARCH_KEY / MEILI_DOCS_KEY> .venv/bin/python search_sim.py \\
        logs/full/<tomesphere lfs run>.eval | tee logs/console/search_sim.txt

Variants: the live setting (keyword "last" matching + semantic, equal-weight RRF) against
keyword "frequency" matching, heavier semantic weight, and each side alone. Scored like the
benchmark: returned ids are mapped to Semantic Scholar corpus ids. No model calls.
"""
import asyncio
import base64
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx
from inspect_ai.log import read_eval_log

from pubdate import published
from tome_agent import _to_corpus_ids

MEILI, SEM = "http://127.0.0.1:17700", "http://127.0.0.1:17800"
DATE_MAX, YEAR_MAX, LIMIT = "2024-10-16", 2024, 25
FETCH = min(LIMIT * 3, 75)  # route.ts: keyword candidates when a date range is active
SEM_K = 150                 # route.ts: semantic candidates when a date range is active
PER_QUESTION = 8
KEYS = dict(l.strip().split("=", 1) for l in open(__import__("os").environ["MEILI_ENV"]) if "=" in l)
client = httpx.Client(timeout=30)


def in_range(pid: str, d: str | None) -> bool:
    p = published(pid, d)
    return bool(re.match(r"^\d{4}", p)) and int(p[:4]) <= YEAR_MAX and p <= DATE_MAX


def meili(q: str, strategy: str | None) -> list[dict]:
    body = {"q": q, "limit": FETCH, "filter": f'(year <= {YEAR_MAX} OR type = "arxiv")'}
    if strategy:
        body["matchingStrategy"] = strategy
    r = client.post(f"{MEILI}/indexes/papers/search", json=body,
                    headers={"Authorization": f"Bearer {KEYS['MEILI_SEARCH_KEY']}"})
    return [h for h in r.json().get("hits", []) if in_range(h["id"], h.get("date"))]


def semantic(q: str) -> list[str]:
    r = client.get(f"{SEM}/search", params={"q": q, "k": SEM_K})
    return [h["id"] for h in r.json().get("hits", [])] if r.status_code == 200 else []


def docs(ids: list[str]) -> dict[str, dict]:
    if not ids:
        return {}
    r = client.post(f"{MEILI}/indexes/papers/documents/fetch",
                    headers={"Authorization": f"Bearer {KEYS['MEILI_DOCS_KEY']}"},
                    json={"ids": [base64.urlsafe_b64encode(i.encode()).decode().rstrip("=") for i in ids],
                          "limit": len(ids)})
    return {h["id"]: h for h in r.json().get("results", [])} if r.status_code == 200 else {}


def fuse(kw: list[dict], sem: list[str], w_sem: float = 1.0) -> list[str]:
    """route.ts fuseSemantic(): RRF (k = 60), semantic-only hits need an index document and a date."""
    score: dict[str, float] = {}
    for i, h in enumerate(kw):
        score[h["id"]] = score.get(h["id"], 0) + 1 / (61 + i)
    for i, pid in enumerate(sem):
        score[pid] = score.get(pid, 0) + w_sem / (61 + i)
    ranked = sorted(score, key=lambda k: -score[k])
    have = {h["id"]: h for h in kw}
    have.update(docs([i for i in ranked if i not in have][:max(LIMIT * 3, 60)]))
    return [i for i in ranked if i in have and in_range(i, have[i].get("date"))][:LIMIT]


def variants(q: str) -> dict[str, list[str]]:
    sem = semantic(q)
    kw_last, kw_freq = meili(q, None), meili(q, "frequency")
    sem_dated = fuse([], sem)  # semantic alone, with the same date check
    return {
        "live (last + semantic)": fuse(kw_last, sem),
        "frequency + semantic": fuse(kw_freq, sem),
        "frequency + 2x semantic": fuse(kw_freq, sem, 2.0),
        "semantic only": sem_dated,
        "keyword last only": [h["id"] for h in kw_last][:LIMIT],
        "keyword frequency only": [h["id"] for h in kw_freq][:LIMIT],
    }


def main(path: str):
    d = json.load(open("logs/qa/in_corpus.json"))
    in_corpus = {c for q, (_, cids) in d["link"].items() if d["in_corpus"].get(q) for c in cids}
    log = read_eval_log(path, resolve_attachments=True)
    jobs = []
    for s in log.samples:
        target = set(json.loads(s.target)["corpus_ids"])
        if not target & in_corpus:
            continue
        qs = dict.fromkeys(e.arguments.get("query") for e in s.events
                           if e.event == "tool" and e.function == "search_papers" and e.arguments.get("query"))
        jobs += [(s.id, target, q) for q in list(qs)[:PER_QUESTION]]
    with ThreadPoolExecutor(2) as pool:  # gentle on the live server
        results = list(pool.map(lambda j: variants(j[2]), jobs))
    cmap = asyncio.run(_to_corpus_ids(sorted({i for r in results for v in r.values() for i in v})))
    names = list(results[0])
    print(f"{len(jobs)} queries from {len({j[0] for j in jobs})} questions whose target is in the snapshot\n")
    for n in names:
        ranks = [next((k + 1 for k, i in enumerate(r[n]) if cmap.get(i) in j[1]), None) for j, r in zip(jobs, results)]
        found = {}
        for j, rk in zip(jobs, ranks):
            found[j[0]] = found.get(j[0], False) or rk is not None
        print(f"{n:24s} top 10: {sum(1 for x in ranks if x and x <= 10):3d}  top 25: {sum(1 for x in ranks if x):3d}"
              f" / {len(ranks)}   questions found: {sum(found.values())}/{len(found)}")
    json.dump([{"sample": j[0], "query": j[2], **r} for j, r in zip(jobs, results)],
              open("logs/diag/search_sim_raw.json", "w"))


if __name__ == "__main__":
    main(sys.argv[1])
