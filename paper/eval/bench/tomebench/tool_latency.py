"""How long each tool call takes, per tool set, from the working time Inspect records for every tool event in the kept
TomeBench logs (written 2026-11-27). Our servers ran on the same laptop as the agents, with up to 3 runs of 4-5
questions at once; the Europe PMC + OpenAlex server is a local wrapper around their public APIs, so its times include
the network.

    .venv/bin/python -u tomebench/tool_latency.py | tee logs/diag/tool_latency.txt
"""
import os
import sys
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import best_log  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
SETS = {"title/abstract": {"registry": "off", "cite": "off", "read": "off"},
        "full text": {"registry": "fta", "cite": "fta", "read": "fta"},
        "Europe PMC + OpenAlex": {"registry": "open", "cite": "openc", "read": "openc"}}
# Calls to names no server offers (some models emit "find<|end|>..." and the like) fail at once; they are left out.
TOOLS = {"search_papers", "get_paper", "get_full_text", "get_figures", "get_entities", "references", "citations",
         "similar_papers", "find_papers_citing_record", "find_in_text", "submit"}


def pct(v: list, p: float) -> float:
    return float(np.percentile(v, p)) if v else float("nan")


def main():
    for name, lanes in SETS.items():
        by_fn, per_q = defaultdict(list), []
        for task, b in lanes.items():
            for m in MODELS:
                log = best_log(f"{m}_{b}", task)
                for x in log.samples if log else []:
                    t = [(e.function, e.working_time) for e in x.events if e.event == "tool" and e.working_time is not None
                         and e.function in TOOLS]
                    for fn, w in t:
                        by_fn[fn].append(w)
                        by_fn["all calls"].append(w)
                    per_q.append(sum(w for _, w in t))
        print(f"\n{name}: {len(by_fn['all calls'])} calls, {len(per_q)} questions; tool time per question median "
              f"{pct(per_q, 50):.1f}s, p90 {pct(per_q, 90):.1f}s")
        for fn in sorted(by_fn, key=lambda f: -len(by_fn[f])):
            v = by_fn[fn]
            print(f"  {fn:16}{len(v):>8}  median {pct(v, 50):6.2f}s  p90 {pct(v, 90):6.2f}s  p99 {pct(v, 99):6.2f}s", flush=True)


if __name__ == "__main__":
    main()
