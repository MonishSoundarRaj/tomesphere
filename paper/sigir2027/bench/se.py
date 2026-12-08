"""Standard error of the mean per-sample score of each log (first score of each sample).

    .venv/bin/python se.py logs/citeme_final/*.eval
"""
import math
import statistics as st
import sys

from inspect_ai.log import read_eval_log

for path in sys.argv[1:]:
    log = read_eval_log(path)
    v = []
    for s in log.samples:
        val = next(iter(s.scores.values())).value
        v.append(float(next(iter(val.values())) if isinstance(val, dict) else val))
    print(f"{log.eval.model.split('/')[-1][:20]:<20} {log.eval.task.split('/')[-1]:<22} n={len(v):>3} "
          f"mean {st.mean(v):.3f}  se {st.stdev(v) / math.sqrt(len(v)):.3f}")
