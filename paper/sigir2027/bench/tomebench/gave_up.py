"""Registry questions an agent left without an answer: had a gold paper already appeared in its tool results, and had it
put the record's identifier into a tool call? (written 2026-11-27)

    .venv/bin/python tomebench/gave_up.py | tee logs/diag/gave_up.txt
"""
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from failures import outcome  # noqa: E402
from report import DATA, best_log, gold_v3, per_question  # noqa: E402
from tasks import to_release  # noqa: E402

ID = re.compile(r"\[([^\]]+)\]")


def main():
    keep = gold_v3()
    recs = {r["id"]: r for r in (json.loads(line) for line in open(f"{DATA}/registry.jsonl"))}
    for m in ["so", "ds", "gl", "qw", "go", "ge"]:
        for b in ("fta", "open"):
            log = best_log(f"{m}_{b}", "registry")
            pq = per_question(log, "registry")
            c = Counter()
            for x in log.samples:
                if x.id not in pq or x.id not in keep:
                    continue
                o = outcome("registry", x, pq[x.id])
                if not o.startswith("no answer"):
                    continue
                c["no answer"] += 1
                c["empty list submitted"] += o == "no answer, submitted none"
                rid, seen, used = recs[x.id]["record_id"].upper(), set(), False
                for e in x.events:
                    if e.event == "tool":
                        used |= rid in json.dumps(e.arguments or {}).upper()
                        seen |= {to_release(i) for i in ID.findall(str(e.result or ""))}
                g = set(keep[x.id])
                c["record id in a call"] += used
                c["a gold paper in results"] += bool(g & seen)
                c["every gold paper in results"] += g <= seen
            print(f"{m}_{b:5}", dict(c), flush=True)


if __name__ == "__main__":
    main()
