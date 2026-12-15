"""How many registry / cite answers were lost to the answer parser (tome_agent._parse_answer): a submitted answer
that is not valid JSON (Claude Sonnet 5.5 often drops the last closing brace) was scored as no answer. For each run,
the questions with no parsed answer whose submitted message still names papers ("paper_id": "...").

    .venv/bin/python tomebench/parse_audit.py | tee logs/diag/tb_parse_audit.txt
"""
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import BENCH, best_log, gold_v3  # noqa: E402

PID = re.compile(r'"paper_id"\s*:\s*"([^"]+)"')


def main():
    kept = gold_v3()
    for lane in sorted(os.path.basename(p) for p in glob.glob(f"{BENCH}/logs/tb/*")):
        for task in ("registry", "cite"):
            log = best_log(lane, task)
            if not log:
                continue
            ok = [x for x in log.samples or [] if not x.error and x.scores and (task != "registry" or x.id in kept)]
            empty = [x for x in ok if not next(iter(x.scores.values())).answer]
            lost = [x for x in empty if x.messages and x.messages[-1].role == "assistant" and PID.search(x.messages[-1].text or "")]
            if empty:
                print(f"{lane:20} {task:9} {len(ok):4} answered, {len(empty):3} no answer, {len(lost):3} of them lost to the parser"
                      + (f" (e.g. {lost[0].id})" if lost else ""), flush=True)


if __name__ == "__main__":
    main()
