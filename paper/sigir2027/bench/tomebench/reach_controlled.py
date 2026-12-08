"""RQ1 controlled for coverage (written 2026-12-01). The gold sets come from the snapshot, so a reviewer can read
"beats Europe PMC" as "covers more of its own gold". Two checks on the per-question reach of an ideal agent
(tomebench/epmc_ceiling.py, logs/diag/epmc_reach_<server>.json):
  (1) the paired comparison on the questions where both tool sets can return every gold paper;
  (2) recall counted only over the gold papers that Europe PMC can return, on every question that has one.

    .venv/bin/python tomebench/reach_controlled.py | tee logs/diag/reach_controlled.txt
"""
import json
import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper_table import BIO, lane  # noqa: E402
from report import BENCH, answer, best_log, gold_v3, paired_p, per_question, to_release  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
REACH = {s: json.load(open(f"{BENCH}/logs/diag/epmc_reach_{s}.json")) for s in ("europe_pmc", "tomesphere_fta")}


def main():
    gold = {"registry": gold_v3(), "cite": {r["id"]: r["gold"] for r in map(json.loads, open(f"{BENCH}/data/tomebench/cite.jsonl"))}}
    for task in ("registry", "cite"):
        e, t = REACH["europe_pmc"][task], REACH["tomesphere_fta"][task]
        full = [q for q in e if q in gold[task] and len(e[q]) == len(gold[task][q]) == len(t.get(q, []))]
        some = [q for q in e if e[q]]
        print(f"{task}{' (biomedical)' if task == 'cite' else ''}: {len(e)} questions; both tool sets reach every gold "
              f"paper on {len(full)}; Europe PMC reaches at least one on {len(some)}")
        for m in MODELS:
            a_log, b_log = best_log(lane(m, "fta", task), task), best_log(lane(m, "open", task), task)
            if not (a_log and b_log):
                continue
            a, b = per_question(a_log, task), per_question(b_log, task)
            qs = [q for q in full if q in a and q in b and (task == "registry" or q in BIO)]
            f1 = (sum(a[q][2] for q in qs) / len(qs), sum(b[q][2] for q in qs) / len(qs)) if qs else (0, 0)
            p = paired_p([a[q][2] for q in qs], [b[q][2] for q in qs]) if qs else 1.0
            rec = []
            for log in (a_log, b_log):
                subs = {x.id: {to_release(i) for i in answer(x).split(",") if i} for x in log.samples}
                rr = [len(subs[q] & set(e[q])) / len(e[q]) for q in some if q in subs and q in a and q in b]
                rec.append(sum(rr) / len(rr) if rr else 0)
            print(f"  {m}  all-reachable questions n={len(qs):3}: F1 {f1[0]:.3f} vs {f1[1]:.3f} p={p:.4f}   "
                  f"recall of the gold Europe PMC can reach: {rec[0]:.3f} vs {rec[1]:.3f}")


if __name__ == "__main__":
    main()
