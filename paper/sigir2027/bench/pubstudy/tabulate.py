"""Per-site table of fetch.py results: articles served to the browser and to the research user
agent, with Wilson 95% intervals, plus the counts behind each failure.

    ../.venv/bin/python -I tabulate.py results200.jsonl
"""
import json
import math
import sys
from collections import Counter, defaultdict


def wilson(k: int, n: int) -> tuple[float, float]:
    if not n:
        return 0.0, 0.0
    p, z = k / n, 1.96
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, c - h), min(1.0, c + h)


rows = [json.loads(l) for l in open(sys.argv[1])]
by = defaultdict(lambda: defaultdict(Counter))
for r in rows:
    by[r["publisher"]][r["client"]][r["outcome"]] += 1
tot = {c: Counter() for c in ("browser", "bot")}
print(f"{'site':<22}{'n':>4}  {'browser':>7} {'95% CI':>11}  {'bot':>4} {'95% CI':>11}   failures (browser | bot)")
for pub in sorted(by, key=lambda p: -by[p]["browser"]["article"]):
    line = f"{pub:<22}"
    n = sum(by[pub]["browser"].values())
    line += f"{n:>4}"
    for c in ("browser", "bot"):
        k = by[pub][c]["article"]
        lo, hi = wilson(k, n)
        line += f"  {k:>5} {100 * lo:>5.0f}-{100 * hi:<3.0f}%"
        tot[c].update(by[pub][c])
    fails = [", ".join(f"{o} {v}" for o, v in by[pub][c].most_common() if o != "article") for c in ("browser", "bot")]
    print(line + "   " + " | ".join(f or "-" for f in fails))
n = sum(tot["browser"].values())
for c in ("browser", "bot"):
    k = tot[c]["article"]
    lo, hi = wilson(k, n)
    print(f"all sites, {c}: {k}/{n} = {100 * k / n:.1f}% (95% CI {100 * lo:.1f}-{100 * hi:.1f}%)  {dict(tot[c])}")
