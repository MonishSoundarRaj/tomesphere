"""The headline metrics of finished eval logs, one line each.

    .venv/bin/python scores.py logs/full/*.eval logs/qa/*.eval
"""
import sys

from inspect_ai.log import read_eval_log

for f in sys.argv[1:]:
    h = read_eval_log(f, header_only=True)
    if not h.results:
        continue
    sa = h.eval.solver_args or {}
    m = "  ".join(f"{k} {v.value:.3f}" for s in h.results.scores for k, v in s.metrics.items() if k != "stderr")
    print(f"{h.eval.model.split('/')[-1][:18]:18s} {h.eval.task:22s} {sa.get('backend', 'tomesphere'):11s} "
          f"{h.results.completed_samples:3d}/{h.results.total_samples:<3d} {m}   {f.split('/')[-1][:19]}")
