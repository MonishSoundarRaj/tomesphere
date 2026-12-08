"""How far Europe PMC's own search gets on registry questions with no agent: search the record id inside the date
window (Europe PMC searches open-access full text as well as abstracts) and score the hits against gold v2. This is
what the open back end returns to an agent that has found the id, so it bounds the Europe PMC + OpenAlex lane.

    .venv/bin/python tomebench/epmc_idcheck.py | tee logs/diag/tb_epmc_idcheck.txt
Writes data/tomebench/epmc_idcheck.json: question id -> Europe PMC hits (as release ids where the paper is in the release).
"""
import json
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, read_jsonl  # noqa: E402
from tasks import to_release  # noqa: E402

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
c = httpx.Client(timeout=60, headers={"User-Agent": "tomebench/1.0"})


def hits(rid: str) -> list[str]:
    q = f'"{rid}" AND FIRST_PDATE:[2026-01-01 TO 2026-05-31]'
    for attempt in range(5):
        try:
            r = c.get(EPMC, params={"query": q, "format": "json", "pageSize": 1000, "resultType": "lite"})
            if r.status_code == 200:
                res = r.json().get("resultList", {}).get("result", [])
                return [to_release(x.get("pmcid") or x.get("doi") or x.get("pmid") or "") for x in res]
        except httpx.HTTPError:
            pass
        time.sleep(2 ** attempt)
    return []


def main():
    gold = json.load(open(f"{OUT}/registry_gold_v2.json"))
    rows, saved = [], {}
    for q in read_jsonl(f"{OUT}/registry.jsonl"):
        g, got = set(gold[q["id"]]), set(hits(q["record_id"]))
        rows.append((q["kind"], len(g & got) / len(g), len(got)))
        saved[q["id"]] = sorted(got)
        time.sleep(0.2)
    json.dump(saved, open(f"{OUT}/epmc_idcheck.json", "w"))
    for kind in ("clinicaltrials", "pdb", None):
        sub = [r for r in rows if kind is None or r[0] == kind]
        print(f"{kind or 'all':15} n={len(sub)} recall {sum(r[1] for r in sub) / len(sub):.3f} "
              f"all found {sum(r[1] == 1 for r in sub) / len(sub):.3f} hits per question {sum(r[2] for r in sub) / len(sub):.1f}")


if __name__ == "__main__":
    main()
