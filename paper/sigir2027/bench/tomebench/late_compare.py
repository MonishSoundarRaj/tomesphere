"""DeepSeek on the hosted service (ds_hosted) and on the Semantic Scholar API (ds_s2) against DeepSeek's other runs,
on the same questions (written 2026-11-28): the find-all subset (tomebench/subset.py) and every reading question.
Each row gives both runs' means on the questions both finished (recall, precision and F1 for registry and cite, as
in tomebench/report.py; accuracy for read) and the paired sign-flip p-value on F1 or accuracy. The ds_fta row on all
its questions shows how far the subset sits from the full set.

    .venv/bin/python -u tomebench/late_compare.py | tee logs/diag/late_compare.txt
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import best_log, paired_p, per_question  # noqa: E402
from subset import subset  # noqa: E402

# ds_hosted2: the hosted rerun of 2026-11-29 on the box, after the site got full-text search, the release citation
# graph, paged full text and the 1.4M PMC bodies; ds_hosted is the same service before (Nov 28)
RUNS = ["ds_hosted", "ds_s2", "ds_hosted2"]
LATE = ["ds_hosted", "ds_s2"]
OTHERS = {"registry": ["ds_fta", "ds_open", "ds_off"], "cite": ["ds_fta", "ds_openc", "ds_off"], "read": ["ds_fta", "ds_openc", "ds_off"]}


def scores(lane: str, task: str) -> dict:
    log = best_log(lane, task)
    pq = per_question(log, task) if log else {}
    keep = set(subset()[task]) if task in ("registry", "cite") else set(pq)
    return {q: v for q, v in pq.items() if q in keep}


def fmt(v: list) -> str:
    m = np.mean(v, axis=0)
    return " ".join(f"{x:.3f}" for x in m)


def main():
    cols = {"registry": "R P F1", "cite": "R P F1", "read": "acc"}
    for task in ("registry", "cite", "read"):
        print(f"\n{task} ({cols[task]}; p on the last)")
        full = per_question(best_log("ds_fta", task), task)
        sub = scores("ds_fta", task)
        print(f"  ds_fta all {len(full)} questions {fmt(list(full.values()))}; on the {len(sub)} here {fmt(list(sub.values()))}")
        for run in RUNS:
            a = scores(run, task)
            print(f"  {run}: {len(a)} finished")
            for other in OTHERS[task] + [r for r in LATE if r != run and run == "ds_hosted2"]:
                b = scores(other, task)
                q = sorted(set(a) & set(b))
                if not q:
                    continue
                x, y = [a[i] for i in q], [b[i] for i in q]
                p = paired_p([v[-1] for v in x], [v[-1] for v in y])
                print(f"    vs {other:9} n={len(q):3}  {fmt(x)}  vs  {fmt(y)}  p={p:.4f}")


if __name__ == "__main__":
    main()
