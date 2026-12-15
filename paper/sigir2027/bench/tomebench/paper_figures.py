"""The paper's result figures, from the same logs and scoring as paper_table.py (written 2026-11-27):

  figures/cost_score.pdf  score against cost per question, for each model with full-text search and with Europe PMC
                          (registry F1, biomedical cite F1, reading accuracy): does access matter more than the model?
  figures/failures.pdf    share of registry questions per outcome (failures.py), per model, our tools against Europe
                          PMC: where agents miss
  figures/access.pdf      DeepSeek V4.1 Flash as access is added: title/abstract search, full-text search only, + paper and
                          full text, all tools

    .venv/bin/python tomebench/paper_figures.py      # also writes .png previews next to the PDFs
Colours: the validated categorical slots of the dataviz reference palette, in order (blue, orange, aqua, yellow);
tool set also has a marker shape, and stacked segments carry labels, so no reading depends on colour alone.
"""
import os
import sys
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from failures import outcome  # noqa: E402
from paper_table import BIO, MODELS, lane  # noqa: E402
from report import BENCH, best_log, gold_v3, per_question, summarize  # noqa: E402

FIG = os.path.join(BENCH, "..", "figures")
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
SHORT = {"so": "Claude Sonnet 5.5", "ds": "DeepSeek V4.1", "gl": "GLM-5.3", "qw": "Qwen3.8 27B", "go": "gpt-oss-120b",
         "ge": "Gemma 4"}
COL_W, TEXT_W = 3.33, 7.0  # inches: one column and the full text width of the ACM sigconf layout

plt.rcParams.update({"font.family": "Helvetica", "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7.5,
                     "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5, "axes.edgecolor": GRID,
                     "axes.linewidth": 0.6, "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK2,
                     "text.color": INK, "pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False})


def family_scores(lane_: str, task: str, keep=None) -> dict:
    """question id -> score (F1 for registry and cite, accuracy for read), on the questions the paper scores."""
    log = best_log(lane_, task)
    pq = per_question(log, task) if log else {}
    i = 0 if task == "read" else 2
    return {q: v[i] for q, v in pq.items() if keep is None or q in keep}


def cost_q(lane_: str, task: str) -> float | None:
    log = best_log(lane_, task)
    return summarize(log, task)["cost_q"] if log else None


def left_titles(fig):
    """Start each left-aligned panel title where the panel's labels start (tick labels, axis label), not at its axis
    line. Call after the layout is final, just before saving."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    for ax in fig.axes:
        t = ax._left_title  # the Text that set_title(..., loc="left") fills
        box = ax.yaxis.get_tightbbox(r)
        if t.get_text() and box is not None and ax.bbox.width:
            t.set_x(min(0.0, (box.x0 - ax.bbox.x0) / ax.bbox.width))


def save(fig, name: str):
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(os.path.join(FIG, f"{name}.{ext}"), dpi=300 if ext == "png" else None, bbox_inches="tight",
                    pad_inches=0.02)
    plt.close(fig)
    print(f"wrote figures/{name}.pdf")


# Label placement for the blue points (our tools), which the Europe PMC reruns do not move: (dx, dy) points, alignment.
LABEL_AT = {("registry", "ge"): (0, 7, "center"),
            ("cite", "ds"): (-4, 0, "right"), ("cite", "so"): (-4, 3, "right"), ("cite", "gl"): (4, -6, "left"),
            ("read", "qw"): (0, 6, "center"), ("read", "go"): (0, -7, "center"),
            ("read", "ge"): (-4, 0, "right")}  # Qwen, gpt-oss and Claude sit within 0.25 decades of each other
TINY = {"so": "Claude", "ds": "DeepSeek", "gl": "GLM", "qw": "Qwen", "go": "gpt-oss", "ge": "Gemma"}  # full names in the caption


def cost_score():
    panels = [("registry", "Registry questions (F1)", gold_v3()), ("cite", "Cite questions, biomedical (F1)", BIO),
              ("read", "Reading questions (accuracy)", None)]
    fig, axes = plt.subplots(1, 3, figsize=(TEXT_W, 2.25), sharey=True)
    for ax, (task, title, keep) in zip(axes, panels):
        pts = []
        for m, _ in MODELS:
            row = {}
            for b in ("fta", "open"):
                s, c = family_scores(lane(m, b, task), task, keep), cost_q(lane(m, b, task), task)
                if s and c:
                    row[b] = (c, sum(s.values()) / len(s))
            if len(row) == 2:
                ax.plot([row["fta"][0], row["open"][0]], [row["fta"][1], row["open"][1]], color="#b9b8b2", lw=0.8, zorder=1)
            for b, (c, y) in row.items():
                ax.scatter(c, y, s=26, marker="o" if b == "fta" else "s", color=BLUE if b == "fta" else ORANGE,
                           edgecolors="white", linewidths=0.9, zorder=3)
            if "fta" in row:
                pts.append((m, *row["fta"]))
        for m, c, y in pts:
            dx, dy, ha = LABEL_AT.get((task, m), (4, 0, "left"))
            ax.annotate(TINY[m], (c, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center", fontsize=6,
                        color=INK)
        ax.set_xscale("log")
        ax.set_xlim(0.003, 0.6)  # DeepSeek's reading questions cost $0.004 each
        ax.set_ylim(0, 1.08)  # room for the Qwen label above its reading point
        ax.set_title(title, loc="left", color=INK)
        ax.set_xlabel("cost per question, US$ (log scale)")
        ax.grid(True, color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}"))
    axes[0].set_ylabel("score")
    handles = [plt.Line2D([], [], marker="o", ls="", color=BLUE, markeredgecolor="white", markersize=5,
                          label="our tools, full-text search"),
               plt.Line2D([], [], marker="s", ls="", color=ORANGE, markeredgecolor="white", markersize=5,
                          label="Europe PMC")]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.06))
    fig.tight_layout(w_pad=1.2)
    save(fig, "cost_score")


OUTCOMES = [("all found", "All citing papers found"), ("record not pinned down", "Record not pinned down"),
            ("id searched, papers missed", "Citers missed"), ("no answer", "No answer")]


def failures():
    """Registry outcomes as four small dumbbell panels: one row per model, our tools (circle) and Europe PMC (square)."""
    keep = gold_v3()
    share = {}  # (model, backend) -> outcome -> share of the registry questions
    for m, _ in MODELS:
        for b in ("fta", "open"):
            log = best_log(f"{m}_{b}", "registry")
            pq = per_question(log, "registry") if log else {}
            c = Counter("no answer" if (o := outcome("registry", x, pq[x.id])).startswith("no answer") else o
                        for x in log.samples if x.id in pq and x.id in keep) if pq else Counter()
            n = sum(c.values())
            if n:
                share[m, b] = {k: c[k] / n for k, _ in OUTCOMES}
    fig, axes = plt.subplots(2, 2, figsize=(COL_W, 2.55), sharey=True)
    rows = [m for m, _ in MODELS]
    for ax, (k, title) in zip(axes.flat, OUTCOMES):
        for i, m in enumerate(rows):
            if (m, "fta") in share and (m, "open") in share:
                a_, b_ = share[m, "fta"][k], share[m, "open"][k]
                ax.plot([a_, b_], [i, i], color="#b9b8b2", lw=0.8, zorder=1)
                ax.scatter(b_, i, s=34, marker="s", color=ORANGE, edgecolors="white", linewidths=0.8, zorder=3)
                ax.scatter(a_, i, s=24, marker="o", color=BLUE, edgecolors="white", linewidths=0.8, zorder=4)
        ax.set_title(title, loc="left", color=INK, fontsize=7)
        ax.set_xlim(-0.03, 0.85)
        ax.set_xticks([0, 0.4, 0.8])
        ax.xaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0, decimals=0))
        ax.set_ylim(len(rows) - 0.5, -0.5)
        ax.grid(True, axis="x", color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0)
        ax.spines["left"].set_visible(False)
    for ax in axes[:, 0]:
        ax.set_yticks(range(len(rows)), [TINY[m] for m in rows])
    handles = [plt.Line2D([], [], marker="o", ls="", color=BLUE, markeredgecolor="white", markersize=5,
                          label="our tools, full-text search"),
               plt.Line2D([], [], marker="s", ls="", color=ORANGE, markeredgecolor="white", markersize=5,
                          label="Europe PMC")]
    fig.legend(handles=handles, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.55, 1.07),
               handletextpad=0.2, columnspacing=1.2)
    fig.tight_layout(h_pad=0.9, w_pad=0.8)
    save(fig, "failures")


def access():
    configs = [("ds_off", "Title/abstract search, all tools"), ("ds_fta_abl_search", "Full-text search only"),
               ("ds_fta_abl_sft", "+ paper and full-text tools"), ("ds_fta", "All tools, full-text search")]
    panels = [("registry", "Registry (F1)", gold_v3()), ("cite", "Cite (F1)", None), ("read", "Reading (accuracy)", None)]
    fig, axes = plt.subplots(1, 3, figsize=(TEXT_W, 1.35), sharey=True)
    for ax, (task, title, keep) in zip(axes, panels):
        scores = {la: family_scores(la, task, keep) for la, _ in configs}
        qs = set.intersection(*(set(s) for s in scores.values() if s))
        for j, (la, _) in enumerate(configs):
            if not scores[la]:
                continue
            v = sum(scores[la][q] for q in qs) / len(qs)
            ax.barh(j, v, height=0.62, color=BLUE)
            ax.text(v + 0.015, j, f"{v:.2f}".lstrip("0"), va="center", fontsize=6.3, color=INK)
        ax.set_title(f"{title}, {len(qs)} questions", loc="left", color=INK)
        ax.set_xlim(0, 1.12)
        ax.set_xticks([0, 0.5, 1])
        ax.grid(True, axis="x", color=GRID, lw=0.5)
        ax.set_axisbelow(True)
        ax.tick_params(axis="y", length=0)
        ax.spines["left"].set_visible(False)
    axes[0].set_yticks(range(len(configs)), [c for _, c in configs])
    axes[0].invert_yaxis()
    fig.tight_layout(w_pad=1.0)
    save(fig, "access")


if __name__ == "__main__":
    cost_score()
    failures()
    access()
