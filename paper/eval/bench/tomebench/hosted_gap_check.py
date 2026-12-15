"""Why DeepSeek with the hosted service (ds_hosted2, after PR #45/#46) stays below the offline full-text server (ds_fta)
on the late subset (written 2026-11-30): do its searches for the record's identifier find the gold papers, what
happens to the gold papers it saw but did not submit (never opened; opened with the identifier visible; opened but
the identifier not visible because Inspect cut the result to its first and last 8 KiB), and which limit ended the
questions with no answer (the sample_limit event: Workers AI under-reports token usage).

    .venv/bin/python tomebench/hosted_gap_check.py | tee logs/diag/hosted_gap_check.txt
"""
import json
import os
import re
import sys
import warnings
from collections import Counter

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import DATA, answer, best_log, gold_v3, to_release  # noqa: E402
from subset import subset  # noqa: E402

LANES = ["ds_hosted2", "ds_fta"]
HIT = re.compile(r"(?m)^(?:\d+\.|-) \[([^\]]+)\]")  # offline "1. [id]" and hosted "- [id]" hit lines
CUT = "was too long to be displayed"
REG = {r["id"]: r for r in map(json.loads, open(f"{DATA}/registry.jsonl"))}


def main():
    gold, sub = gold_v3(), subset()
    for lane in LANES:
        log = {x.id: x for x in best_log(lane, "registry").samples}
        fate, calls, n_id, held, total = Counter(), Counter(), 0, 0, 0
        for q in sub["registry"]:
            if q not in log or q not in gold:
                continue
            x, rid, g = log[q], REG[q]["record_id"].upper(), set(gold[q])
            submitted = {to_release(a) for a in answer(x).split(",") if a}
            seen, reads, best = set(), {}, None
            for e in x.events:
                if e.event != "tool":
                    continue
                calls[e.function] += 1
                if e.function == "search_papers":
                    hits = {to_release(i) for i in HIT.findall(str(e.result))}
                    seen |= hits
                    if rid in json.dumps(e.arguments).upper():
                        best = max(best or 0, len(g & hits))
                if e.function == "get_full_text":
                    r = str(e.result)
                    reads.setdefault(to_release(str((e.arguments or {}).get("id", ""))), []).append((rid in r.upper(), CUT in r))
            if best is not None:
                n_id, held, total = n_id + 1, held + best, total + len(g)
            for p in g & seen:
                rr = reads.get(p)
                fate["submitted" if p in submitted else "dropped, never opened" if not rr else
                     "dropped, identifier visible" if any(v for v, _ in rr) else
                     "dropped, identifier cut" if any(c for _, c in rr) else "dropped, identifier not in text"] += 1
        print(f"{lane} registry: {n_id} questions with a search for the identifier, holding {held}/{total} = "
              f"{held / max(1, total):.2f} of their gold papers; get_full_text calls {calls['get_full_text']}")
        print(f"  gold papers seen in search: {dict(fate.most_common())}")
        for task in ("registry", "cite"):
            lim = Counter(next((e.type for e in x.events if e.event == "sample_limit"), "none")
                          for x in best_log(lane, task).samples if x.id in sub[task])
            print(f"  {task}: limit that ended a question {dict(lim)}")


if __name__ == "__main__":
    main()
