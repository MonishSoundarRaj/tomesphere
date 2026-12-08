"""How much of each gold set a perfect agent could reach with each tool set (written 2026-11-26).

The gold sets come from the snapshot (registry: papers whose text cites the record; cite: window papers citing both
papers), so a tool set over other data may not reach all of them. A perfect agent here makes the ideal calls:
  registry  search_papers for the record id itself, 25 hits, window dates
  cite      citations of each cited paper (window dates on Europe PMC; our tool has no dates, so all of its at most
            100 citers, which every cited paper's citers fit), and the papers on both lists (biomedical questions)
and the ceiling is the share of gold papers it gets back, on Europe PMC + OpenAlex and on our full-text server.

    .venv/bin/python -u tomebench/epmc_ceiling.py [europe_pmc|tomesphere_fta] | tee -a logs/diag/epmc_ceiling.txt
"""
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import DATA, gold_v3  # noqa: E402
from tasks import to_release  # noqa: E402

SERVERS = {"europe_pmc": ("http://127.0.0.1:7916", "http://127.0.0.1:7917"),
           "tomesphere_fta": ("http://127.0.0.1:7913", "http://127.0.0.1:7913")}
ID = re.compile(r"\[([^\]]+)\]")
REACH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "logs", "diag", "epmc_reach")


def call(url: str, name: str, args: dict) -> str:
    for _ in range(3):
        try:
            r = httpx.post(f"{url}/call", json={"name": name, "arguments": args}, timeout=300)
            return "\n".join(x.get("text", "") for x in r.json().get("content", []))
        except (httpx.HTTPError, ValueError):
            continue
    return ""


def got(text: str) -> set:
    return {to_release(i) for i in ID.findall(text)}


def registry(q: dict, server: str) -> list:
    """the gold papers the ideal calls return"""
    lo, hi = q["window"]
    hits = got(call(SERVERS[server][0], "search_papers", {"query": q["record_id"], "k": 25, "date_min": lo, "date_max": hi}))
    return sorted(hits & set(q["gold"]))


def cite(q: dict, server: str) -> list:
    lo, hi = q["window"]
    a, b = (got(call(SERVERS[server][1], "citations", {"id": p, "date_min": lo, "date_max": hi, "k": 100}))
            for p in (q["paper_a"], q["paper_b"]))
    return sorted(a & b & set(q["gold"]))


def main():
    gold3 = gold_v3()  # the scored registry questions and their gold, as in the paper
    reg = [q | {"gold": gold3[q["id"]]} for line in open(f"{DATA}/registry.jsonl") for q in [json.loads(line)]
           if q["id"] in gold3]
    cit = [q for line in open(f"{DATA}/cite.jsonl") for q in [json.loads(line)] if q["domain"] == "bio"]
    for server in sys.argv[1:] or SERVERS:
        with ThreadPoolExecutor(3) as ex:
            rs = list(ex.map(lambda q: registry(q, server), reg))
            cs = list(ex.map(lambda q: cite(q, server), cit))
        # per question, the gold papers each ideal call reached (tomebench/reach_controlled.py reads these)
        json.dump({"registry": {q["id"]: x for q, x in zip(reg, rs)}, "cite": {q["id"]: x for q, x in zip(cit, cs)}},
                  open(f"{REACH}_{server}.json", "w"))
        r = [len(x) / len(q["gold"]) for q, x in zip(reg, rs)]
        c = [len(x) / len(q["gold"]) for q, x in zip(cit, cs)]
        print(f"{server:15} registry ({len(r)} q): mean recall ceiling {sum(r) / len(r):.3f}, all reachable on "
              f"{sum(x == 1 for x in r)}; cite biomedical ({len(c)} q): {sum(c) / len(c):.3f}, all reachable on "
              f"{sum(x == 1 for x in c)}", flush=True)


if __name__ == "__main__":
    main()
