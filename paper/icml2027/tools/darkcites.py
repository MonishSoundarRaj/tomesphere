"""Appendix figure of the ICML version (written 2026-12-15): citation edges that only our parsed reference lists hold,
by the citing paper's year, figures/darkcites.pdf. Data: release/logs/citations_by_year.json (citations_by_year.py),
whose totals match counts.json (gaps.edges_in_openalex, gaps.edges_only_references).

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/darkcites.py
"""
import json
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(f"{HERE}/../../release/logs/citations_by_year.json")
OUT = os.path.abspath(f"{HERE}/../figures/darkcites")
AQUA, YELLOW, BLUE, INK, INK2, GRID, LIGHT = "#1baf7a", "#eda100", "#2a78d6", "#0b0b0b", "#52514e", "#e4e3df", "#d9d8d3"
TEXT_W, Y0, Y1 = 6.75, 2005, 2026

plt.rcParams.update({"font.family": "Helvetica", "font.size": 6.8, "axes.titlesize": 7.4, "xtick.labelsize": 6.3,
                     "ytick.labelsize": 6.3, "axes.edgecolor": GRID, "axes.linewidth": 0.6, "xtick.color": INK2,
                     "ytick.color": INK2, "text.color": INK, "pdf.fonttype": 42, "axes.spines.top": False,
                     "axes.spines.right": False})


def main():
    d = [r for r in json.load(open(DATA)) if r["year"] and Y0 <= r["year"] <= Y1]
    by = {(r["year"], r["domain"]): r for r in d}
    years = list(range(Y0, Y1 + 1))
    fig, (a, b) = plt.subplots(1, 2, figsize=(TEXT_W, 2.2), gridspec_kw={"width_ratios": [1.0, 1.25]})
    for dom, col, lab in (("bio", AQUA, "biomedical citing papers"), ("arxiv", YELLOW, "arXiv citing papers")):
        ys = [100 * by[(y, dom)]["parsed_only"] / max(1, by[(y, dom)]["parsed_only"] + by[(y, dom)]["openalex"])
              if (y, dom) in by else None for y in years]
        a.plot(years, ys, color=col, linewidth=1.6, marker="o", markersize=2.6, label=lab)
    r26 = by[(2026, "bio")]
    a.annotate(f"2026: {100 * r26['parsed_only'] / (r26['parsed_only'] + r26['openalex']):.0f}%", xy=(2026, 49),
               xytext=(2019.2, 58), fontsize=6.2, color=INK,
               arrowprops={"arrowstyle": "-", "color": INK2, "linewidth": 0.6})
    a.set_ylim(0, 105)
    a.set_ylabel("edges only in parsed lists (%)", color=INK2)
    a.set_title("(a) Share of each year's citation edges\nthat OpenAlex does not list", loc="left", pad=4)
    a.legend(frameon=False, fontsize=6.2, loc="center left")
    a.grid(axis="y", color=GRID, linewidth=0.5)
    oa = [by[(y, "bio")]["openalex"] / 1e6 if (y, "bio") in by else 0 for y in years]
    po = [by[(y, "bio")]["parsed_only"] / 1e6 if (y, "bio") in by else 0 for y in years]
    b.bar(years, oa, color=LIGHT, edgecolor="white", linewidth=0.6, label="also in OpenAlex")
    b.bar(years, po, bottom=oa, color=BLUE, edgecolor="white", linewidth=0.6, label="only in our parsed reference lists")
    b.set_ylabel("edges (millions)", color=INK2)
    b.set_title("(b) Citation edges of biomedical citing papers, by year\n(2026: January to August)", loc="left", pad=4)
    b.legend(frameon=False, fontsize=6.2, loc="upper left")
    b.grid(axis="y", color=GRID, linewidth=0.5)
    b.set_axisbelow(True)
    for ax in (a, b):
        ax.set_xlim(Y0 - 0.7, Y1 + 0.7)
        ax.set_xticks([2005, 2010, 2015, 2020, 2026])
    fig.tight_layout(w_pad=2.0)
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None)
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
