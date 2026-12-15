"""Figure 1 of the ICML version (written 2026-12-12, synced with ../sigir2027/tools/teaser.py 2026-12-14): figures/teaser.pdf and .png.

  (a) biomedical cite F1 per model, Europe PMC against our tools with full-text search
      (from tables/tomebench.tex, written by bench/tomebench/paper_table.py)
  (b) reading accuracy with Inspect's 16 KiB cap and with paging, per model and tool set
      (from ../sigir2027/bench/logs/diag/read_offset_check.txt, lanes *_fta and *_openc, all 300 questions)

    ../sigir2027/bench/.venv/bin/python tools/teaser.py

The numbers are copied from those two files; update them here if the runs change.
Colours and markers as in bench/tomebench/paper_figures.py: blue circle = our tools, orange square = Europe PMC.
"""
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402

FIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "figures")
BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, INK2, GRID, LINK = "#0b0b0b", "#52514e", "#e4e3df", "#b9b8b2"
TEXT_W = 6.75  # inches: ICML text width

plt.rcParams.update({"font.family": "Helvetica", "font.size": 7, "axes.titlesize": 7.5, "xtick.labelsize": 6.5,
                     "ytick.labelsize": 6.5, "legend.fontsize": 6.5, "axes.edgecolor": GRID, "axes.linewidth": 0.6,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK2, "text.color": INK,
                     "pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False})

# (a) biomedical cite F1: model -> (Europe PMC, our tools with full text)
CITE = [("Claude Sonnet 5.5", .76, .94), ("DeepSeek V4.1 Flash", .75, .97), ("GLM-5.3", .65, .93),
        ("Qwen3.8 27B", .60, .92), ("gpt-oss-120b", .15, .19), ("Gemma 4 26B-A4B", .25, .49)]
# (b) reading accuracy: model -> {tool set: (16 KiB cap, paging)}
READ = [("DeepSeek V4.1 Flash", {"ours": (.907, .987), "epmc": (.510, .683)}),
        ("Qwen3.8 27B", {"ours": (.853, .973), "epmc": (.333, .593)}),
        ("gpt-oss-120b", {"ours": (.717, .973), "epmc": (.280, .587)}),
        ("Gemma 4 26B-A4B", {"ours": (.690, .877), "epmc": (.357, .477)})]
STYLE = {"ours": (BLUE, "o", 24), "epmc": (ORANGE, "s", 30)}


def axis(ax, title):
    ax.set_title(title, loc="left", color=INK)
    ax.set_xlim(0, 1.02)
    ax.set_xticks([0, .25, .5, .75, 1])
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    ax.grid(True, axis="x", color=GRID, lw=0.5)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)


def main():
    fig, (a, b) = plt.subplots(1, 2, figsize=(TEXT_W, 1.79), gridspec_kw={"wspace": 0.5})  # 1.95 until 2026-12-15: titles now start at the labels, so the box is narrower

    # (a) same agent and model, different tools
    for i, (m, epmc, ours) in enumerate(CITE):
        a.plot([epmc, ours], [i, i], color=LINK, lw=0.9, zorder=1)
        a.scatter(epmc, i, s=STYLE["epmc"][2], marker="s", color=ORANGE, edgecolors="white", linewidths=0.8, zorder=3)
        a.scatter(ours, i, s=STYLE["ours"][2], marker="o", color=BLUE, edgecolors="white", linewidths=0.8, zorder=4)
        a.annotate(f"{ours:.2f}", (ours, i), xytext=(5, 0), textcoords="offset points", va="center", fontsize=6,
                   color=INK2)
    a.axvline(.76, color=INK2, lw=0.6, ls=(0, (3, 2)), zorder=0)
    a.annotate("Claude with Europe PMC", (.76, 5.75), xytext=(-3, 0), textcoords="offset points", ha="right",
               va="center", fontsize=6, color=INK2)
    a.set_yticks(range(len(CITE)), [m for m, *_ in CITE])
    a.set_ylim(5.95, -0.5)
    axis(a, "(a) Same model, different tools: biomedical cite F1")
    a.set_xlabel("set F1")

    # (b) a harness default: the 16 KiB cap on tool output, then paging
    for i, (m, runs) in enumerate(READ):
        for k, dy in (("ours", -0.17), ("epmc", 0.17)):
            col, mk, s = STYLE[k]
            cap, page = runs[k]
            b.plot([cap, page], [i + dy, i + dy], color=col, lw=0.9, alpha=0.45, zorder=1)
            b.scatter(cap, i + dy, s=s, marker=mk, facecolors="white", edgecolors=col, linewidths=1.0, zorder=3)
            b.scatter(page, i + dy, s=s, marker=mk, color=col, edgecolors="white", linewidths=0.8, zorder=4)
    go_cap, go_page = READ[2][1]["epmc"]
    b.annotate(f"+{round(100 * (go_page - go_cap))} points", (go_page, 2.17), xytext=(6, 0), textcoords="offset points",
               va="center", fontsize=6, color=INK2)
    b.set_yticks(range(len(READ)), [m for m, _ in READ])
    b.set_ylim(len(READ) - 0.5, -0.5)
    axis(b, "(b) A harness default: reading accuracy, whole text vs. pages")
    b.set_xlabel("accuracy")

    handles = [plt.Line2D([], [], marker="o", ls="", color=BLUE, markeredgecolor="white", markersize=5,
                          label="our tools over the snapshot"),
               plt.Line2D([], [], marker="s", ls="", color=ORANGE, markeredgecolor="white", markersize=5,
                          label="Europe PMC"),
               plt.Line2D([], [], marker="o", ls="", markerfacecolor="white", markeredgecolor=INK2, markersize=5,
                          label="(b) whole text, 16 KiB cap"),
               plt.Line2D([], [], marker="o", ls="", color=INK2, markeredgecolor="white", markersize=5,
                          label="(b) in pages, same cap")]
    fig.legend(handles=handles, loc="upper center", ncol=4, frameon=False, bbox_to_anchor=(0.5, 1.10))
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"teaser.{ext}"), dpi=300 if ext == "png" else None, bbox_inches="tight",
                    pad_inches=0.02)
    print("wrote figures/teaser.pdf")


if __name__ == "__main__":
    main()
