"""Scores of benchmark runs: one line per log (task, model, back end, samples, metrics, tool calls), and with -v
one line per sample.

    .venv/bin/python tomebench/scores.py logs/tb/<lane> [...] [-v]
"""
import glob
import sys

from inspect_ai.log import read_eval_log

verbose = "-v" in sys.argv
for d in [a for a in sys.argv[1:] if a != "-v"]:
    for path in sorted(glob.glob(f"{d}/*.eval")):
        log = read_eval_log(path)
        args = log.eval.solver_args or {}
        metrics = {f"{s.name}" + ("" if k == "mean" else f"_{k}"): round(v.value, 3)
                   for s in (log.results.scores if log.results else []) for k, v in s.metrics.items()}
        samples = log.samples or []
        calls = [s.metadata.get("tome_calls", 0) for s in samples]
        print(f"{log.eval.task:10} {log.eval.model.split('/')[-1]:32} backend={args.get('backend', '-')} tools={args.get('tools', True)} "
              f"only={args.get('only') or '-'} n={len(samples)} {metrics} calls/q={sum(calls) / max(1, len(calls)):.1f} "
              f"errors={sum(1 for s in samples if s.error)} [{path.split('/')[-1][:19]}]")
        if verbose:
            for s in samples:
                sc = next(iter((s.scores or {}).values()), None)
                print(f"   {s.id:22} {sc.value if sc else '-'} {sc.explanation if sc else ''} calls={s.metadata.get('tome_calls')}")
