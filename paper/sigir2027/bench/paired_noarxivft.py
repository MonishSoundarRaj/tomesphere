"""Paired comparison of a DeepSeek run with arXiv full text (before) and without it (after), on the
questions both runs finished. Per question: the first score metric value (CiteME correct; PaSa R@20, R@50).

    .venv/bin/python paired_noarxivft.py BEFORE.eval AFTER.eval
"""
import sys

from inspect_ai.log import read_eval_log


def per_sample(f):
    out = {}
    for s in read_eval_log(f).samples or []:
        if s.error or not s.scores:
            continue
        v = next(iter(s.scores.values())).value
        if isinstance(v, dict):
            v = tuple(float(x) for x in v.values())
        elif isinstance(v, str):
            v = (1.0 if v == "C" else 0.0,)
        else:
            v = (float(v),)
        out[s.id] = v
    return out


b, a = per_sample(sys.argv[1]), per_sample(sys.argv[2])
ids = sorted(set(b) & set(a), key=str)
k = len(b[ids[0]])
print(f"{len(ids)} questions in both (before {len(b)}, after {len(a)})")
for j in range(k):
    mb = sum(b[i][j] for i in ids) / len(ids)
    ma = sum(a[i][j] for i in ids) / len(ids)
    up = sum(a[i][j] > b[i][j] for i in ids)
    down = sum(a[i][j] < b[i][j] for i in ids)
    print(f"metric {j}: before {mb:.3f}  after {ma:.3f}  better on {up}, worse on {down}, same on {len(ids) - up - down}")
