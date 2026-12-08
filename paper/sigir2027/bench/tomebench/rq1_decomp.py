"""How much of RQ1 is the model and how much the tool set (written 2026-12-01; reviewers read "access matters more
than the model" against Table 2). On the questions all twelve runs (six models, full-text search and Europe PMC +
OpenAlex) completed, per find-all family: the 6x2 table of mean F1 split into model, tool set and interaction sums of
squares, and, per question, the same split after removing each question's mean.

    .venv/bin/python tomebench/rq1_decomp.py | tee logs/diag/rq1_decomp.txt
"""
import os
import sys
import warnings

import numpy as np

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper_table import BIO, lane  # noqa: E402
from report import best_log, gold_v3, per_question  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]


def split(x: np.ndarray) -> tuple:
    """x[model, tool]: shares of the model, tool and interaction sums of squares"""
    g = x.mean()
    sm = x.shape[1] * ((x.mean(1) - g) ** 2).sum()
    st = x.shape[0] * ((x.mean(0) - g) ** 2).sum()
    tot = ((x - g) ** 2).sum()
    return sm / tot, st / tot, (tot - sm - st) / tot


def main():
    for task, keep in (("registry", set(gold_v3())), ("cite", BIO)):
        pq = {(m, b): per_question(best_log(lane(m, b, task), task), task) for m in MODELS for b in ("fta", "open")}
        qs = sorted(set.intersection(*(set(v) for v in pq.values())) & keep)
        y = np.array([[[pq[m, b][q][2] for q in qs] for b in ("fta", "open")] for m in MODELS])  # model, tool, q
        means = y.mean(2)
        sm, st, si = split(means)
        resid = y - y.mean((0, 1), keepdims=True)  # remove each question's mean
        tot = (resid ** 2).sum()
        gm = (y.shape[1] * y.shape[2]) * ((means.mean(1) - means.mean()) ** 2).sum()
        gt = (y.shape[0] * y.shape[2]) * ((means.mean(0) - means.mean()) ** 2).sum()
        print(f"{task}{' (biomedical)' if task == 'cite' else ''}: {len(qs)} questions all 12 runs completed")
        print("  mean F1, full-text search / Europe PMC: " + ", ".join(f"{m} {means[i, 0]:.2f}/{means[i, 1]:.2f}"
                                                                       for i, m in enumerate(MODELS)))
        print(f"  spread across models: {np.ptp(means[:, 0]):.2f} with full-text search, {np.ptp(means[:, 1]):.2f} "
              f"with Europe PMC; tool-set effect per model {', '.join(f'{d:+.2f}' for d in means[:, 0] - means[:, 1])}")
        print(f"  6x2 table of means: model {sm:.0%}, tool set {st:.0%}, interaction {si:.0%} of the sum of squares")
        print(f"  per question, after each question's mean: model {gm / tot:.0%}, tool set {gt / tot:.0%}, "
              f"the rest (interactions and noise) {1 - (gm + gt) / tot:.0%}")


if __name__ == "__main__":
    main()
