"""How paging met Inspect's 16 KiB cap (2026-12-13, for the paper's "Output cap and paging" paragraph).

get_full_text returns 24,000 characters by default, more than the cap, so Inspect still cuts a page to its first and
last 8 KiB unless the agent asks for fewer characters or reads from an offset. Per reading run with paging: share of
get_full_text results that Inspect cut, of calls with max_chars <= 16000 and of calls with an offset. Then the find-all
logs whose agents used an offset (the servers have it since 2026-11-29; gpt-oss passed one before it existed), and
Claude's two halves of the arXiv cite questions with our tools (the second half ran on 2026-12-13, with paging).

    .venv/bin/python tomebench/page_cut_check.py | tee logs/diag/page_cut_check.txt
"""
import glob
import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inspect_ai.log import read_eval_log  # noqa: E402
from report import BENCH, best_log  # noqa: E402

LANES = [f"{m}_{b}" for b in ("off", "fta", "openc") for m in ("ds", "qw", "go", "ge")] + ["so_fta", "so_openc"]
CUT = "too long to be displayed"  # Inspect's note at the top of a cut tool result (model/_call_tools.py)


def full_text_calls(sample):
    return [tc for m in sample.messages for tc in (getattr(m, "tool_calls", None) or [])
            if tc.function.endswith("get_full_text")]


def main():
    print("Reading runs with paging: get_full_text results cut by the 16 KiB cap")
    shares = []
    for lane in LANES:
        log = best_log(lane, "read")
        calls = [tc for s in log.samples for tc in full_text_calls(s)]
        cut = sum(m.role == "tool" and (m.function or "").endswith("get_full_text") and CUT in m.text[:300]
                  for s in log.samples for m in s.messages)
        small = sum(int((tc.arguments or {}).get("max_chars") or 24000) <= 16000 for tc in calls)
        off = sum(bool((tc.arguments or {}).get("offset")) for tc in calls)
        shares.append(cut / len(calls))
        print(f"  {lane:9s} calls {len(calls):5d}  cut {cut / len(calls):4.0%}  max_chars<=16000 {small / len(calls):4.0%}"
              f"  offset {off / len(calls):4.0%}")
    print(f"  range of cut shares: {min(shares):.0%}-{max(shares):.0%}")

    print("\nFind-all logs with an offset in a get_full_text call")
    for p in sorted(glob.glob(f"{BENCH}/logs/tb/*/*_registry_*.eval") + glob.glob(f"{BENCH}/logs/tb/*/*_cite_*.eval")):
        calls = [tc for s in read_eval_log(p).samples or [] for tc in full_text_calls(s)]
        off = sum(bool((tc.arguments or {}).get("offset")) for tc in calls)
        if off:
            print(f"  {os.path.relpath(p, BENCH)}  get_full_text {len(calls)}, with offset {off}")

    print("\nClaude, arXiv cite questions with our tools (logs/tb/so_fta): F1 by half")
    bio = set(open(f"{BENCH}/data/tomebench/cite_bio_ids.txt").read().strip().split(","))
    for p in sorted(glob.glob(f"{BENCH}/logs/tb/so_fta/*_cite_*.eval")):
        rows = []
        for s in read_eval_log(p).samples or []:
            if str(s.id) in bio or s.error:
                continue
            calls = full_text_calls(s)
            rows.append((len(calls), sum(bool((tc.arguments or {}).get("offset")) for tc in calls),
                         next(iter(s.scores.values())).value["f1"]))
        if rows:
            mean = lambda xs: sum(xs) / len(xs) if xs else float("nan")  # noqa: E731
            print(f"  {os.path.basename(p)[:19]}  questions {len(rows)}  F1 {mean([r[2] for r in rows]):.3f}  "
                  f"with get_full_text {sum(1 for r in rows if r[0])} (F1 {mean([r[2] for r in rows if r[0]]):.3f}), "
                  f"with an offset {sum(1 for r in rows if r[1])}; without full text F1 {mean([r[2] for r in rows if not r[0]]):.3f}")


if __name__ == "__main__":
    main()
