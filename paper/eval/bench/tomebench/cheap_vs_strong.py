"""Does a cheap model with our tools beat a strong model with public APIs? DeepSeek V4.1 Flash with full-text search
against Claude Sonnet 5.5 with Europe PMC + OpenAlex, on the questions both completed (written 2026-11-27).

    .venv/bin/python tomebench/cheap_vs_strong.py | tee logs/diag/cheap_vs_strong.txt
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper_figures import cost_q, family_scores  # noqa: E402
from paper_table import BIO  # noqa: E402
from report import gold_v3, paired_p  # noqa: E402

for task, lanes, keep in [("registry", ("ds_fta", "so_open"), gold_v3()), ("cite", ("ds_fta", "so_openc"), BIO),
                          ("read", ("ds_fta", "so_openc"), None)]:
    a, b = (family_scores(la, task, keep) for la in lanes)
    qs = sorted(set(a) & set(b))
    x, y = [a[q] for q in qs], [b[q] for q in qs]
    print(f"{task:9}{len(qs):>4} q  DeepSeek+ours {sum(x) / len(qs):.3f} (${cost_q(lanes[0], task):.3f}/q)  "
          f"Claude+EPMC {sum(y) / len(qs):.3f} (${cost_q(lanes[1], task):.3f}/q)  p={paired_p(x, y):.4f}")
