"""Figure 3 of the ICML version (written 2026-12-14): what the snapshot and the benchmark cover, field by field,
figures/fields.pdf.

  left:  biomedical papers per OpenAlex field; arXiv papers per primary arXiv archive (1.35M arXiv papers have no
         OpenAlex field). Bar: papers; dark part: full text in the release; label: papers and share with full text
         (release/logs/field_counts.json, written by release/field_counts.py from the released files)
  right: the benchmark's questions in each field, per family. A question belongs to the field most of its gold papers
         share (registry, cite) or to its source paper's field (reading).

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/fields.py
"""
import json
import os
import sys
from collections import Counter

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REL = os.path.abspath(f"{HERE}/../../release")
sys.path.insert(0, os.path.abspath(f"{HERE}/../../sigir2027/bench/tomebench"))
sys.path.insert(0, REL)
from field_counts import ARXIV  # noqa: E402
from report import DATA, gold_v3  # noqa: E402

OUT = os.path.abspath(f"{HERE}/../figures/fields")
AQUA, YELLOW, INK, INK2, GRID, LIGHT = "#1baf7a", "#eda100", "#0b0b0b", "#52514e", "#e4e3df", "#dcdbd6"
TEXT_W = 6.75
TOP_BIO = 13  # fields shown by name; the rest are summed
SHORT = {"Biochemistry, Genetics and Molecular Biology": "Biochemistry, genetics, mol. bio.",
         "Agricultural and Biological Sciences": "Agricultural and biological sci.",
         "Immunology and Microbiology": "Immunology and microbiology", "Environmental Science": "Environmental science",
         "Health Professions": "Health professions", "Social Sciences": "Social sciences",
         "Materials Science": "Materials science", "Computer Science": "Computer science"}

plt.rcParams.update({"font.family": "Helvetica", "font.size": 6.5, "axes.titlesize": 7.2, "xtick.labelsize": 6,
                     "ytick.labelsize": 6.3, "axes.edgecolor": GRID, "axes.linewidth": 0.6, "xtick.color": INK2,
                     "ytick.color": INK, "text.color": INK, "pdf.fonttype": 42, "axes.spines.top": False,
                     "axes.spines.right": False})


def question_fields() -> dict:
    """(domain, row) -> Counter of families, for every benchmark question"""
    g = gold_v3()
    qs = [("registry", "bio", q["id"], g[q["id"]]) for q in map(json.loads, open(f"{DATA}/registry.jsonl")) if q["id"] in g]
    qs += [("cite", q["domain"], q["id"], q["gold"]) for q in map(json.loads, open(f"{DATA}/cite.jsonl"))]
    qs += [("reading", q["domain"], q["id"], q["gold"]) for q in map(json.loads, open(f"{DATA}/read.jsonl"))]
    ids = sorted({p for *_, ps in qs for p in ps})
    db = duckdb.connect()
    db.execute("create temp table want(id varchar)")
    db.executemany("insert into want values (?)", [(p,) for p in ids])
    arch = {a: k for k, v in ARXIV.items() for a in v}
    row = {}
    for pid, src, field, cats in db.execute(f"select id, source, field, categories from '{REL}/dist/papers/*.parquet' "
                                            "join want using (id)").fetchall():
        row[pid] = ("arxiv", arch.get((cats or [""])[0].split(".")[0], "Other")) if src == "arxiv" else \
            ("bio", field or "No OpenAlex field")
    out = {}
    for fam, dom, _, ps in qs:
        r = Counter(row[p][1] for p in ps if p in row and row[p][0] == dom).most_common(1)[0][0]  # same-domain papers
        out.setdefault((dom, r), Counter())[fam] += 1
    return out


def panel(fig, spec, title, rows, counts, q, fams, col):
    names = [r for r, _ in rows]
    y = list(range(len(rows)))[::-1]
    ax = fig.add_subplot(spec[0])
    for yi, (r, v) in zip(y, rows):
        ax.barh(yi, v["papers"] / 1e6, height=0.66, color=LIGHT, linewidth=0)
        ax.barh(yi, v["fulltext"] / 1e6, height=0.66, color=col, linewidth=0)
        lab = (f"{v['papers'] / 1e6:.2f}M, {v['fulltext'] / v['papers']:.0%}" if v["papers"] >= 1e6 else
               f"{v['papers'] / 1e3:.0f}K, {v['fulltext'] / v['papers']:.0%}")
        inside = v["papers"] / 1e6 > 0.62 * counts  # a long bar carries its label inside
        ax.text(v["papers"] / 1e6 - counts * 0.015 if inside else v["papers"] / 1e6 + counts * 0.015, yi, lab,
                va="center", ha="right" if inside else "left", fontsize=5.8,
                color="white" if inside and v["fulltext"] / v["papers"] > 0.85 else INK2)  # white only on the dark part
    ax.set_yticks(y, [SHORT.get(n, n) for n in names])
    ax.set_xlim(0, counts)
    ax.tick_params(axis="y", length=0)
    ax.spines["left"].set_visible(False)
    ax.grid(axis="x", color=GRID, linewidth=0.5)
    ax.set_axisbelow(True)
    ax.set_xlabel("papers (millions); dark: full text released", fontsize=6.2, color=INK2)
    ax.set_title(title, loc="left", pad=17)  # above the heatmap column headers
    ax.set_ylim(-0.6, len(rows) - 0.4)

    hx = fig.add_subplot(spec[1], sharey=ax)
    cmap = LinearSegmentedColormap.from_list("one_hue", ["#ffffff", col])
    peak = max(max(q.get(r, Counter()).values(), default=0) for r in names)
    for yi, r in zip(y, names):
        for xi, fam in enumerate(fams):
            n = q.get(r, Counter())[fam]
            hx.add_patch(plt.Rectangle((xi - 0.47, yi - 0.4), 0.94, 0.8, facecolor=cmap(0.15 + 0.85 * n / peak) if n
                                       else "#f6f6f3", edgecolor="white", linewidth=0.8))
            if n:
                hx.text(xi, yi, str(n), ha="center", va="center", fontsize=5.8,
                        color="white" if n / peak > 0.45 else INK)
    hx.set_xlim(-0.5, len(fams) - 0.5)
    hx.set_xticks(range(len(fams)), fams, rotation=0, fontsize=5.6)
    hx.xaxis.tick_top()
    hx.tick_params(axis="both", length=0)
    for s in hx.spines.values():
        s.set_visible(False)
    plt.setp(hx.get_yticklabels(), visible=False)
    hx.set_xlabel("questions", fontsize=6.2, color=INK2)


def main():
    fc = json.load(open(f"{REL}/logs/field_counts.json"))
    q = question_fields()
    bio = sorted(((k, v) for k, v in fc["bio"].items() if k != "No OpenAlex field"), key=lambda kv: -kv[1]["papers"])
    rest = bio[TOP_BIO:]
    bio = bio[:TOP_BIO] + [(f"{len(rest)} other fields", {"papers": sum(v["papers"] for _, v in rest),
                                                          "fulltext": sum(v["fulltext"] for _, v in rest)}),
                           ("No OpenAlex field", fc["bio"]["No OpenAlex field"])]
    qb = {r: q.get(("bio", r), Counter()) for r, _ in bio}
    qb[f"{len(rest)} other fields"] = sum((q.get(("bio", r), Counter()) for r, _ in rest), Counter())
    arx = sorted(fc["arxiv"].items(), key=lambda kv: -kv[1]["papers"])
    qa = {r: q.get(("arxiv", r), Counter()) for r, _ in arx}
    assert sum(sum(c.values()) for c in qb.values()) == 558 and sum(sum(c.values()) for c in qa.values()) == 220

    fig = plt.figure(figsize=(TEXT_W, 2.75))
    gs = fig.add_gridspec(1, 2, width_ratios=[1.12, 1.0], wspace=0.62, left=0.205, right=0.985, top=0.85, bottom=0.13)
    left = gs[0].subgridspec(1, 2, width_ratios=[2.0, 1.2], wspace=0.06)
    right = gs[1].subgridspec(1, 2, width_ratios=[2.2, 0.8], wspace=0.06)
    panel(fig, left, f"(a) Biomedical: {sum(v['papers'] for _, v in bio) / 1e6:.2f}M papers", bio, 2.6, qb,
          ["registry", "cite", "reading"], AQUA)
    panel(fig, right, f"(b) arXiv: {sum(v['papers'] for _, v in arx) / 1e6:.2f}M papers", arx, 1.05, qa,
          ["cite", "reading"], YELLOW)
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None)
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
