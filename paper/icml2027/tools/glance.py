"""Figure 2 of the ICML version (written 2026-12-14): the snapshot and the benchmark at a glance, figures/glance.pdf.

  (a) papers per domain, with and without full text in the release      (release/logs/counts.json)
  (b) citation edges between snapshot papers, by where they come from    (release/logs/counts.json)
  (c) questions per family, by domain and record type                    (the benchmark's question files, gold v3)
  (d) gold papers per find-all question                                   (same)

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/glance.py
Release numbers come only from counts.json (count_release.py). Colours as in paper_figures.py: aqua = biomedical,
yellow = arXiv, blue = what only our pipeline adds; every segment is labelled, so no reading depends on colour.
"""
import json
import os
import sys
from collections import Counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402
import numpy as np  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.abspath(f"{HERE}/../../sigir2027/bench")
sys.path.insert(0, f"{BENCH}/tomebench")
from report import DATA, gold_v3  # noqa: E402

COUNTS = os.path.abspath(f"{HERE}/../../release/logs/counts.json")
OUT = os.path.abspath(f"{HERE}/../figures/glance")
BLUE, AQUA, YELLOW = "#2a78d6", "#1baf7a", "#eda100"
INK, INK2, GRID, LIGHT = "#0b0b0b", "#52514e", "#e4e3df", "#d9d8d3"
TEXT_W = 6.75  # inches: ICML text width

plt.rcParams.update({"font.family": "Helvetica", "font.size": 7, "axes.labelsize": 7, "axes.titlesize": 7.5,
                     "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "axes.edgecolor": GRID, "axes.linewidth": 0.6,
                     "xtick.color": INK2, "ytick.color": INK2, "axes.labelcolor": INK2, "text.color": INK,
                     "pdf.fonttype": 42, "axes.spines.top": False, "axes.spines.right": False})


def bar(ax, y, segs, h=0.56):
    """one horizontal stacked bar: segs = [(value, colour, label, label colour)]; a 2pt surface gap between fills"""
    x = 0
    for v, c, lab, lc in segs:
        ax.barh(y, v, left=x, height=h, color=c, edgecolor="white", linewidth=1.0)
        if lab:
            ax.text(x + v / 2, y, lab, ha="center", va="center", fontsize=6.2, color=lc)
        x += v


def tidy(ax, title):
    ax.set_title(title, loc="left", pad=4)
    ax.spines["left"].set_visible(False)
    ax.tick_params(axis="y", length=0)
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)


def main():
    c = json.load(open(COUNTS))
    fig, axes = plt.subplots(1, 4, figsize=(TEXT_W, 1.55), gridspec_kw={"width_ratios": [1.15, 0.9, 1.15, 1.0]})

    # (a) papers, with and without full text
    ax = axes[0]
    bio, arx = c["biomedical_papers"], c["papers_by_source"]["arxiv"]
    bio_ft, arx_ft = c["fulltext_with_body"]["biomedical"], c["fulltext_with_body"]["arxiv"]
    for y, tot, ft, col in [(1, bio, bio_ft, AQUA), (0, arx, arx_ft, YELLOW)]:
        bar(ax, y, [(ft / 1e6, col, "", INK), ((tot - ft) / 1e6, LIGHT, "", INK)])
        ax.text(tot / 1e6 + 0.12, y, f"{ft / 1e6:.2f}M of {tot / 1e6:.2f}M", va="center", fontsize=6.2, color=INK2)
    ax.set_yticks([1, 0], ["biomedical", "arXiv"])
    ax.set_xlabel("papers (millions)")
    ax.set_xlim(0, 9.2)
    ax.set_xticks([0, 2, 4, 6])
    tidy(ax, "(a) Papers; colour: full text released")

    # (b) citation edges by source
    ax = axes[1]
    oa, refs = c["gaps"]["edges_in_openalex"] / 1e6, c["gaps"]["edges_only_references"] / 1e6
    bar(ax, 1, [(oa, LIGHT, "", INK)])
    bar(ax, 0, [(refs, BLUE, "", INK)])
    for y, v in [(1, oa), (0, refs)]:
        ax.text(v + 1, y, f"{v:.1f}M", va="center", fontsize=6.2, color=INK2)
    ax.set_yticks([1, 0], ["also in\nOpenAlex", "only in our\nparsed refs"])
    ax.set_xlabel("citation edges (millions)")
    ax.set_xlim(0, 50)
    tidy(ax, f"(b) Citations: {c['rows']['citations'] / 1e6:.1f}M edges")

    # (c) questions per family
    ax = axes[2]
    g = gold_v3()
    reg = Counter(q["kind"] for q in map(json.loads, open(f"{DATA}/registry.jsonl")) if q["id"] in g)
    cite = [json.loads(line) for line in open(f"{DATA}/cite.jsonl")]
    read = Counter(json.loads(line)["domain"] for line in open(f"{DATA}/read.jsonl"))
    cd = Counter(q["domain"] for q in cite)
    bar(ax, 2, [(reg["clinicaltrials"], AQUA, str(reg["clinicaltrials"]), "white"), (reg["pdb"], AQUA, str(reg["pdb"]), "white")])
    bar(ax, 1, [(cd["bio"], AQUA, str(cd["bio"]), "white"), (cd["arxiv"], YELLOW, str(cd["arxiv"]), INK)])
    bar(ax, 0, [(read["bio"], AQUA, str(read["bio"]), "white"), (read["arxiv"], YELLOW, str(read["arxiv"]), INK)])
    ax.set_yticks([2, 1, 0], ["registry\n(trials, PDB)", "cite", "reading"])
    ax.set_xlabel("questions")
    ax.set_xlim(0, 300)
    tidy(ax, f"(c) Questions: {sum(reg.values()) + len(cite) + sum(read.values())} in three families")

    # (d) gold papers per find-all question
    ax = axes[3]
    kind = {q["id"]: q["kind"] for q in map(json.loads, open(f"{DATA}/registry.jsonl"))}
    groups = [("registry, trials", [len(v) for k, v in g.items() if kind[k] == "clinicaltrials"], AQUA),
              ("registry, PDB", [len(v) for k, v in g.items() if kind[k] == "pdb"], AQUA),
              ("cite, bio", [len(q["gold"]) for q in cite if q["domain"] == "bio"], AQUA),
              ("cite, arXiv", [len(q["gold"]) for q in cite if q["domain"] == "arxiv"], YELLOW)]
    rng = np.random.default_rng(0)
    for i, (lab, xs, col) in enumerate(groups):
        y = len(groups) - 1 - i
        ax.scatter(np.array(xs) + rng.uniform(-0.22, 0.22, len(xs)), y + rng.uniform(-0.25, 0.25, len(xs)), s=3,
                   color=col, alpha=0.55, linewidths=0)
        med = float(np.median(xs))
        ax.plot([med, med], [y - 0.34, y + 0.34], color=INK, linewidth=1.2)
        ax.text(max(xs) + 0.6, y, f"{sum(xs)}", va="center", fontsize=6.2, color=INK2)
    ax.set_yticks(range(len(groups))[::-1], [lab for lab, _, _ in groups])
    ax.set_xlabel("gold papers per question")
    ax.set_xlim(0, 21)
    tidy(ax, "(d) Find-all gold sets")

    fig.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=AQUA, label="biomedical"),
                        plt.Rectangle((0, 0), 1, 1, color=YELLOW, label="arXiv")],
               loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.13), fontsize=6.5)
    fig.tight_layout(w_pad=1.2)
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None, bbox_inches="tight")
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
