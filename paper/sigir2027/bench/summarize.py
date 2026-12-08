# Summarize an eval log: score, tool calls, tokens, cost per question.
#   P_IN=0.30 P_OUT=1.20 P_CACHED=0.006 python summarize.py logs/full/<file>.eval
import glob
import os
import statistics as st
import sys
from collections import Counter

from inspect_ai.log import read_eval_log

PRICE = {"input": float(os.environ.get("P_IN", 0.30)), "output": float(os.environ.get("P_OUT", 1.20)),
         "cached": float(os.environ.get("P_CACHED", 0.006))}  # $ per 1M tokens (DeepSeek V4.1 Flash on Workers AI)
path = sys.argv[1] if len(sys.argv) > 1 else sorted(glob.glob("logs/**/*.eval", recursive=True))[-1]
log = read_eval_log(path)
scores, calls, toks_in, toks_out, toks_cr, fallbacks, tools = [], [], [], [], [], 0, Counter()
for s in log.samples:
    sc = next(iter(s.scores.values()))
    scores.append(float(sc.value))
    n = [tc.function for m in s.messages if m.role == "assistant" for tc in (m.tool_calls or [])]
    tools.update(n)
    calls.append(len(n))
    u = next(iter(s.model_usage.values()), None)
    toks_in.append(u.input_tokens if u else 0)
    toks_out.append(u.output_tokens if u else 0)
    toks_cr.append((u.input_tokens_cache_read or 0) if u else 0)
    fallbacks += bool(s.metadata.get("tome_fallback"))
    print(f"{sc.value:4.2f}  calls={len(n):2d}  in={toks_in[-1]:>8,}  {(sc.explanation or '')[:110]}")
cost = (sum(toks_in) * PRICE["input"] + sum(toks_cr) * PRICE["cached"] + sum(toks_out) * PRICE["output"]) / 1e6
print(f"\n{len(scores)} questions  recall@30 mean {st.mean(scores):.3f}  hits {sum(v > 0 for v in scores)}")
print(f"tool calls/question median {st.median(calls)}  fallbacks {fallbacks}")
print(f"tokens/question median in {int(st.median(toks_in)):,} cached {int(st.median(toks_cr)):,} out {int(st.median(toks_out)):,}")
print(f"cost total ${cost:.2f}  per question ${cost / len(scores):.3f}")
print("tools:", dict(tools.most_common()))
