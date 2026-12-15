"""Appendix figure of the ICML version (written 2026-12-15): the benchmark with one real question per family, shortened,
figures/questions.pdf. The same content as ../sigir2027/figures/benchmark.excalidraw, drawn like the result figures.

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/questions.py
Question counts from the question files; window size from data/tomebench/window_ids.tsv (any id -> window paper).
"""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(f"{HERE}/../../sigir2027/bench/tomebench"))
from report import DATA, gold_v3  # noqa: E402

OUT = os.path.abspath(f"{HERE}/../figures/questions")
BLUE, ORANGE, AQUA, VIOLET = "#2a78d6", "#eb6834", "#1baf7a", "#7b5cc4"
INK, INK2 = "#0b0b0b", "#52514e"
TINT = {BLUE: "#edf3fc", ORANGE: "#fdf1ec", AQUA: "#ebf8f2", VIOLET: "#f3effb", INK2: "#f5f5f2"}
W, H = 6.75, 2.35

plt.rcParams.update({"font.family": "Helvetica", "text.color": INK, "pdf.fonttype": 42})


def box(ax, x, y, w, h, edge, fill=True, lw=1.0):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=0.07", linewidth=lw,
                                edgecolor=edge, facecolor=TINT[edge] if fill else "white"))


def arrow(ax, a, b, color=INK2):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>,head_length=4.5,head_width=2.6", linewidth=1.0, color=color,
                                 shrinkA=0, shrinkB=0))


def main():
    g = gold_v3()
    n_reg = sum(1 for line in open(f"{DATA}/registry.jsonl") if json.loads(line)["id"] in g)
    n_cite = sum(1 for _ in open(f"{DATA}/cite.jsonl"))
    n_read = sum(1 for _ in open(f"{DATA}/read.jsonl"))
    window = len({line.rstrip("\n").split("\t")[1] for line in open(f"{DATA}/window_ids.tsv")})

    fig = plt.figure(figsize=(W, H))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.axis("off")

    # the window
    box(ax, 0.05, 0.62, 1.0, 1.1, BLUE)
    ax.text(0.55, 1.5, "2026 papers", ha="center", va="center", fontsize=8.5, fontweight="bold", color=BLUE)
    ax.text(0.55, 1.12, f"{window:,}", ha="center", va="center", fontsize=8)
    ax.text(0.55, 0.88, "January to May", ha="center", va="center", fontsize=7, color=INK2)

    # the three families, one real question each
    fams = [(ORANGE, f"Registry ({n_reg})", "Which papers cite the semaglutide-bound\nGLP-1 receptor structure? (no PDB ID given)"),
            (AQUA, f"Cite ({n_cite})", "Which papers cite both MSP-Podcast and\nDawn of the transformer era?"),
            (VIOLET, f"Reading ({n_read})", "What 96-hour LC50 did fluopyram show\nin zebrafish embryos? (six options)")]
    ys = [1.6, 0.92, 0.24]
    for (col, title, q), y in zip(fams, ys):
        box(ax, 1.35, y, 2.3, 0.6, col)
        ax.text(1.45, y + 0.47, title, ha="left", va="center", fontsize=7.8, fontweight="bold", color=col)
        ax.text(1.45, y + 0.21, q, ha="left", va="center", fontsize=6.6, color=INK, linespacing=1.25)
        arrow(ax, (1.05, 1.17), (1.35, y + 0.3), color=col)
        arrow(ax, (3.65, y + 0.3), (3.95, y + 0.3), color=col)

    # the agent and its score
    box(ax, 3.95, 0.24, 1.05, 1.96, INK2)
    ax.text(4.475, 1.92, "Agent", ha="center", va="center", fontsize=8.5, fontweight="bold")
    ax.text(4.475, 1.6, "ReAct in Inspect\n6 models\n~25 tool calls", ha="center", va="center", fontsize=6.8,
            color=INK2, linespacing=1.3)
    ax.plot([4.08, 4.87], [1.22, 1.22], color="#c9c8c2", linewidth=0.8, linestyle=(0, (3, 2)))
    ax.text(4.475, 0.98, "Score", ha="center", va="center", fontsize=8.5, fontweight="bold")
    ax.text(4.475, 0.62, "find-all: recall,\nprecision, F1\nreading: accuracy", ha="center", va="center",
            fontsize=6.8, color=INK2, linespacing=1.3)

    # one tool set per run
    box(ax, 5.3, 0.24, 1.42, 1.96, ORANGE, fill=False, lw=0.9)
    ax.text(6.01, 1.98, "One tool set per run", ha="center", va="center", fontsize=7.8, fontweight="bold")
    sets = [("no tools", INK2, False), ("ours: title/abstract search", BLUE, False), ("ours: full-text search", BLUE, True),
            ("Europe PMC API", ORANGE, False)]
    for i, (lab, col, fill) in enumerate(sets):
        y = 1.55 - i * 0.4
        box(ax, 5.42, y, 1.18, 0.3, col, fill=fill, lw=0.8)
        ax.text(6.01, y + 0.15, lab, ha="center", va="center", fontsize=6.6, color=INK)
    arrow(ax, (5.3, 1.3), (5.0, 1.3))
    arrow(ax, (5.0, 1.12), (5.3, 1.12))

    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None)
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
