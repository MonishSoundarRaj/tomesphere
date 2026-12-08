"""How long each finished eval took: model, task, samples, hours. For planning the final runs.

    .venv/bin/python run_times.py [glob]
"""
import glob
import sys
from datetime import datetime

from inspect_ai.log import read_eval_log

for f in sorted(glob.glob(sys.argv[1] if len(sys.argv) > 1 else "logs/*/*.eval")):
    if "/check/" in f or "/superseded/" in f:
        continue
    h = read_eval_log(f, header_only=True)
    s = h.stats
    if h.status != "success" or not s.started_at or not s.completed_at:
        continue
    hours = (datetime.fromisoformat(s.completed_at) - datetime.fromisoformat(s.started_at)).total_seconds() / 3600
    sa = h.eval.solver_args or {}
    print(f"{f.split('/')[1]:14s} {h.eval.model.split('/')[-1][:20]:20s} {h.eval.task:22s} "
          f"{sa.get('backend', 'tomesphere'):11s} n={h.eval.dataset.samples:3d}  {hours:5.1f} h  {s.started_at[:16]}")
