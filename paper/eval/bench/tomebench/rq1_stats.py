"""RQ1 with intervals and a multiple-comparison correction (written 2026-12-01, for reviewers who asked for both):
each model with full-text search against Europe PMC + OpenAlex, per find-all family, on the questions both runs
completed: mean F1 difference, a 95% paired bootstrap interval (10,000 resamples of questions), the paired sign-flip
p-value of report.paired_p, and Holm's adjustment over the twelve model-family comparisons. Reading is listed apart:
it measures access (Section 6), so it is not part of the corrected family.

    .venv/bin/python tomebench/rq1_stats.py | tee logs/diag/rq1_stats.txt
"""
import os
import random
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper_table import BIO, lane  # noqa: E402
from report import best_log, gold_v3, paired_p, per_question  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]


def scores(m: str, b: str, task: str, keep) -> dict:
    log = best_log(lane(m, b, "registry" if task == "registry" else "cite" if task == "cite_bio" else "read"),
                   "registry" if task == "registry" else "cite" if task == "cite_bio" else "read")
    if not log:
        return {}
    pq = per_question(log, "registry" if task == "registry" else "cite" if task == "cite_bio" else "read")
    i = 0 if task == "read" else 2
    return {q: v[i] for q, v in pq.items() if keep is None or q in keep}


def boot(d: list, n: int = 10000, seed: int = 20261201) -> tuple:
    rng, k = random.Random(seed), len(d)
    means = sorted(sum(d[rng.randrange(k)] for _ in range(k)) / k for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n) - 1]


def holm(ps: list) -> list:
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    adj, run = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        run = max(run, min(1.0, (len(ps) - rank) * ps[i]))
        adj[i] = run
    return adj


def main():
    keep = {"registry": set(gold_v3()), "cite_bio": BIO, "read": None}
    rows = []
    for task in ("registry", "cite_bio", "read"):
        for m in MODELS:
            a, b = scores(m, "fta", task, keep[task]), scores(m, "open", task, keep[task])
            qs = sorted(set(a) & set(b))
            if not qs:
                continue
            d = [a[q] - b[q] for q in qs]
            lo, hi = boot(d)
            rows.append([task, m, len(qs), sum(a[q] for q in qs) / len(qs), sum(b[q] for q in qs) / len(qs),
                         sum(d) / len(d), lo, hi, paired_p([a[q] for q in qs], [b[q] for q in qs])])
    fam = [r for r in rows if r[0] != "read"]
    for r, h in zip(fam, holm([r[8] for r in fam])):
        r.append(h)
    print("full-text search vs Europe PMC + OpenAlex: n, mean (ours, theirs), difference [95% bootstrap CI], p, "
          "Holm-adjusted p over the 12 find-all comparisons")
    for r in rows:
        h = f"  Holm {r[9]:.4f}" if len(r) > 9 else "  (reading: not in the corrected family)"
        print(f"  {r[0]:9} {r[1]}  n={r[2]:3}  {r[3]:.3f} vs {r[4]:.3f}  diff {r[5]:+.3f} [{r[6]:+.3f}, {r[7]:+.3f}]  "
              f"p={r[8]:.4f}{h}")


if __name__ == "__main__":
    main()
