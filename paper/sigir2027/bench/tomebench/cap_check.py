"""What Inspect's 16 KiB cap on tool output cost each tool set (written 2026-12-01): DeepSeek reruns with
--max-tool-output 65536 (tomebench/box_cap_lanes.sh, stopped when Workers AI coverage ended at 00:00 UTC Dec 1)
against the runs with the default cap, paired on the questions the rerun finished. ds_fta (default cap) on the same
questions shows where the comparison between tool sets stood.

    .venv/bin/python tomebench/cap_check.py | tee logs/diag/cap_check.txt
"""
import os
import sys
import warnings

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import best_log, paired_p, per_question  # noqa: E402

PAIRS = [("ds_hosted_cap64", "ds_hosted2", "registry"), ("ds_hosted_cap64", "ds_hosted2", "cite"),
         ("ds_open_cap64", "ds_open", "registry"), ("ds_openc_cap64", "ds_openc", "cite"),
         ("ds_s2_cap64", "ds_s2", "read")]


def main():
    print("lane (64 KiB cap) vs the same tool set with the default 16 KiB cap, on the questions the rerun finished;"
          "\nF1 for registry and cite, accuracy for read; p: paired sign-flip test\n")
    for cap, base, task in PAIRS:
        a, b = per_question(best_log(cap, task), task), per_question(best_log(base, task), task)
        f = per_question(best_log("ds_fta", task), task)
        qs = [q for q in a if q in b]
        i = 0 if task == "read" else 2
        mean = lambda d: sum(d[q][i] for q in qs) / max(1, len(qs))  # noqa: E731
        up, down = sum(a[q][i] > b[q][i] for q in qs), sum(a[q][i] < b[q][i] for q in qs)
        fta = f"; ds_fta {mean(f):.3f}" if all(q in f for q in qs) else ""
        print(f"{cap:16} {task:8} n={len(qs):3}  64 KiB {mean(a):.3f}  16 KiB {mean(b):.3f}  "
              f"diff {mean(a) - mean(b):+.3f}  p={paired_p([a[q][i] for q in qs], [b[q][i] for q in qs]):.2f}  "
              f"(better {up}, worse {down}){fta}")


if __name__ == "__main__":
    main()
