"""Appendix figure of the ICML version (written 2026-12-15): every find-all question against every main run,
figures/heatmap.pdf. One column per question, sorted by mean F1 over the runs (hardest on the right); one row per
model and tool set; colour: the question's F1 in that run. Each question of the hard subset
(data/tomebench/hard_subset.json: questions that at most one of Claude, DeepSeek, GLM and Qwen answers exactly with
full text) gets a tick above its column.

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/heatmap.py
"""
import json
import os
import sys

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(f"{HERE}/../../sigir2027/bench/tomebench"))
from paper_table import BIO, lane  # noqa: E402
from report import DATA, best_log, per_question  # noqa: E402

OUT = os.path.abspath(f"{HERE}/../figures/heatmap")
BLUE, INK, INK2, GRID = "#2a78d6", "#0b0b0b", "#52514e", "#e4e3df"
TEXT_W = 6.75
MODELS = [("so", "Claude"), ("ds", "DeepSeek"), ("gl", "GLM"), ("qw", "Qwen"), ("go", "gpt-oss"), ("ge", "Gemma")]
SETS = [("fta", "full text"), ("off", "title/abstract"), ("open", "Europe PMC")]

plt.rcParams.update({"font.family": "Helvetica", "font.size": 6.6, "axes.titlesize": 7.4, "xtick.labelsize": 6,
                     "ytick.labelsize": 5.9, "text.color": INK, "pdf.fonttype": 42})


def panel(ax, task, keep, hard, title, hard_label):
    rows, labels = [], []
    for m, mn in MODELS:
        for b, bn in SETS:
            log = best_log(lane(m, b, task), task)
            if not log:
                continue
            pq = per_question(log, task)
            rows.append(pq)
            labels.append(f"{mn}, {bn}")
    qs = sorted({q for r in rows for q in r if keep(q)})
    mat = np.array([[r[q][2] if q in r else np.nan for q in qs] for r in rows])
    order = np.argsort(-np.nanmean(mat, axis=0), kind="stable")
    mat, qs = mat[:, order], [qs[i] for i in order]
    cmap = LinearSegmentedColormap.from_list("one_hue", ["#ffffff", BLUE])
    cmap.set_bad("#f0efea")
    ax.imshow(mat, aspect="auto", cmap=cmap, vmin=0, vmax=1, interpolation="nearest")
    ax.set_yticks(range(len(labels)), labels)
    ax.set_xticks([])
    for y in range(len(labels) - 1):
        if labels[y].split(",")[0] != labels[y + 1].split(",")[0]:
            ax.axhline(y + 0.5, color="white", linewidth=1.6)
    xs = [i for i, q in enumerate(qs) if q in hard]
    for x in xs:  # one tick above each hard-subset question
        ax.plot([x, x], [-1.5, -0.75], color=INK, linewidth=0.7, clip_on=False, solid_capstyle="butt")
    ax.text(-2, -1.1, hard_label.format(n=len(xs)), ha="right", va="center", fontsize=5.9, color=INK2)
    ax.set_title(f"{title}: {len(qs)} questions, sorted by mean F1 over the runs (easiest on the left)", loc="left", pad=9)
    for s in ax.spines.values():
        s.set_visible(False)
    return len(qs)


def main():
    hard = json.load(open(f"{DATA}/hard_subset.json"))
    fig, axes = plt.subplots(2, 1, figsize=(TEXT_W, 5.4), gridspec_kw={"height_ratios": [1.0, 0.82]})
    panel(axes[0], "registry", lambda q: True, set(hard["registry"]), "(a) Registry questions", "hard subset ({n})")
    panel(axes[1], "cite", lambda q: q in BIO, set(hard["cite"]), "(b) Biomedical cite questions",
          f"hard subset ({{n}} of its {len(hard['cite'])} cite)")
    sm = plt.cm.ScalarMappable(cmap=LinearSegmentedColormap.from_list("one_hue", ["#ffffff", BLUE]),
                               norm=plt.Normalize(0, 1))
    cb = fig.colorbar(sm, ax=axes, orientation="horizontal", fraction=0.025, pad=0.03, aspect=60)
    cb.set_label("F1 of the question in that run (grey: not run)", fontsize=6.3, color=INK2)
    cb.ax.tick_params(labelsize=6, colors=INK2)
    cb.outline.set_visible(False)
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None, bbox_inches="tight")
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
