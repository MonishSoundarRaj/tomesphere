"""How often agents opened arXiv full text: get_full_text calls on arXiv ids per log, and the share
of samples with at least one. Tomesphere stopped serving arXiv full text on 2026-11-18.

    .venv/bin/python fulltext_calls.py logs/citeme_final/*.eval
"""
import re
import sys

from inspect_ai.log import read_eval_log

ARXIV = re.compile(r"^(\d{4}\.\d{4,5}|[a-z-]+(\.[a-z]{2})?/\d{7})(v\d+)?$", re.I)
for path in sys.argv[1:]:
    log = read_eval_log(path)
    calls = arxiv = used = 0
    for s in log.samples:
        ids = [str((tc.arguments or {}).get("id", "")).strip() for m in s.messages if m.role == "assistant"
               for tc in (m.tool_calls or []) if tc.function == "get_full_text"]
        a = sum(bool(ARXIV.match(i)) for i in ids)
        calls, arxiv, used = calls + len(ids), arxiv + a, used + (a > 0)
    print(f"{log.eval.model.split('/')[-1][:20]:<20} {log.eval.task.split('/')[-1]:<20} samples {len(log.samples):>3}  "
          f"get_full_text {calls:>4} (arXiv {arxiv:>4})  samples with an arXiv full text {used:>3}  {path.split('/')[-1][:19]}")
