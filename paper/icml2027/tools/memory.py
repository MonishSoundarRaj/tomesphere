"""Figure 3 of the ICML version (written 2026-12-15): memory against tools, figures/memory.pdf.

For DeepSeek V4.1 Flash, gpt-oss-120b and Gemma 4, the score with no tools (hollow) and with our tools (filled) on two
older literature benchmarks and on the three families of the benchmark. The older benchmarks were run with the nine
tools reading arXiv full text beyond the release (Appendix "The Tools on Older Benchmarks"); ours with the full-text
tool set. Each benchmark keeps its own metric.

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/memory.py
The numbers are copied from ../sigir2027/bench/RESULTS.md (CiteME, PaSa RealScholarQuery; "no tools -> with tools")
and tables/tomebench.tex (written by paper_table.py); update them here if the runs change.
"""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "figures", "memory")
BLUE, GREY = "#2a78d6", "#8a8984"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
COL_W = 3.25  # inches: ICML column width

MODELS = ["DeepSeek", "gpt-oss", "Gemma"]
GROUPS = [  # (label, metric, ours?, {model: (no tools, with tools)})
    ("CiteME", "top-1 accuracy", False, {"DeepSeek": (0.723, 0.857), "gpt-oss": (0.168, 0.487), "Gemma": (0.202, 0.588)}),
    ("PaSa RealScholarQuery", "recall@20", False,
     {"DeepSeek": (0.209, 0.390), "gpt-oss": (0.003, 0.220), "Gemma": (0.008, 0.252)}),
    ("Ours: registry", "F1", True, {"DeepSeek": (0.00, 0.82), "gpt-oss": (0.00, 0.28), "Gemma": (0.00, 0.28)}),
    ("Ours: cite, biomedical", "F1", True, {"DeepSeek": (0.00, 0.97), "gpt-oss": (0.00, 0.19), "Gemma": (0.00, 0.49)}),
    ("Ours: reading", "accuracy, 6 options", True,
     {"DeepSeek": (0.37, 0.99), "gpt-oss": (0.24, 0.97), "Gemma": (0.35, 0.88)}),
]

plt.rcParams.update({"font.family": "Helvetica", "font.size": 6.5, "xtick.labelsize": 6.2, "ytick.labelsize": 5.9,
                     "axes.edgecolor": GRID, "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK,
                     "text.color": INK, "pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False})


def main():
    fig, ax = plt.subplots(figsize=(COL_W, 2.75))
    y, ticks, labels = 0.0, [], []
    for gi, (name, metric, ours, vals) in enumerate(GROUPS):
        col = BLUE if ours else GREY
        if gi:
            y -= 0.32  # gap between benchmarks
        ax.text(-0.02, y + 0.02, f"{name}", ha="right", va="bottom", fontsize=6.6, fontweight="bold", color=INK,
                transform=ax.get_yaxis_transform())
        ax.text(1.0, y + 0.02, metric, ha="right", va="bottom", fontsize=5.8, color=INK2,
                transform=ax.get_yaxis_transform())
        y -= 0.40
        for m in MODELS:
            a, b = vals[m]
            ax.plot([a, b], [y, y], color=col, linewidth=1.3, alpha=0.45, solid_capstyle="round", zorder=1)
            ax.scatter([a], [y], s=16, facecolor="white", edgecolor=col, linewidth=1.1, zorder=2)
            ax.scatter([b], [y], s=16, color=col, edgecolor="white", linewidth=0.5, zorder=3)
            ticks.append(y)
            labels.append(m)
            y -= 0.43
        if name == "Ours: reading":
            ax.plot([1 / 6, 1 / 6], [y + 0.2, y + 3 * 0.43 + 0.05], color=INK2, linewidth=0.7, linestyle=(0, (2, 2)))
            ax.text(1 / 6 + 0.01, y + 0.2, "chance", fontsize=5.6, color=INK2, va="bottom")
    ax.set_yticks(ticks, labels)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    ax.set_xlim(-0.025, 1.02)
    ax.set_xticks([0, 0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_ylim(y + 0.1, 0.35)
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.set_xlabel("score", color=INK2)
    handles = [plt.Line2D([], [], marker="o", ls="", markerfacecolor="white", markeredgecolor=INK2, markersize=4.5,
                          label="no tools (memory)"),
               plt.Line2D([], [], marker="o", ls="", color=INK2, markersize=4.5, label="with our tools")]
    ax.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.45, 1.0), ncol=2, frameon=False, fontsize=6.2,
              handletextpad=0.3, columnspacing=1.2)
    fig.subplots_adjust(left=0.36, right=0.97, top=0.93, bottom=0.12)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None)
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
