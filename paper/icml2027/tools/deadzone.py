"""Appendix figure of the ICML version (written 2026-12-15): where the evidence sits in the text the full-text tool
returns, against what Inspect's 16 KiB cap on tool output lets an agent see, figures/deadzone.pdf.

The tool returns "# title / id and license / body" (release/kit/tomesphere_mcp.py get_full_text), cut at 24,000
characters unless the agent asks for more; Inspect then keeps the first and last 8 KiB of that text. One row per
paper, sorted by length: grey, the paper's text; green, what a default call lets the agent see; dots, the evidence
sentence of each reading question (a) and every mention of the record's identifier in each registry gold paper (b),
green where the agent can see it and red where it cannot.

    cd ../sigir2027/bench && .venv/bin/python ../../icml2027/tools/deadzone.py
Also prints the share of evidence hidden without paging and with paging (24,000-character pages, each cut the same way).
"""
import json
import os
import re
import sys

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from figstyle import left_titles  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(f"{HERE}/../../sigir2027/bench/tomebench"))
from report import DATA, gold_v3  # noqa: E402

DIST = os.path.abspath(f"{HERE}/../../release/dist")
OUT = os.path.abspath(f"{HERE}/../figures/deadzone")
PAGE, HALF = 24000, 8192  # characters per call; bytes Inspect keeps at each end
GREEN, RED, GREY, INK, INK2, GRID = "#1baf7a", "#d64545", "#d9d8d3", "#0b0b0b", "#52514e", "#e4e3df"
XMAX = 120_000
TEXT_W = 6.75

plt.rcParams.update({"font.family": "Helvetica", "font.size": 6.8, "axes.titlesize": 7.4, "xtick.labelsize": 6.3,
                     "ytick.labelsize": 6.3, "axes.edgecolor": GRID, "axes.linewidth": 0.6, "xtick.color": INK2,
                     "ytick.color": INK2, "text.color": INK, "pdf.fonttype": 42, "axes.spines.top": False,
                     "axes.spines.right": False})


def texts(ids: set) -> dict:
    """paper -> the text get_full_text builds for it"""
    db = duckdb.connect()
    db.execute("create temp table want(id varchar)")
    db.executemany("insert into want values (?)", [(p,) for p in sorted(ids)])
    out = {}
    for t in ("fulltext", "fulltext_nc", "fulltext_arxiv"):
        src = "text_source" if t == "fulltext_arxiv" else "null"
        for pid, title, lic, body, s in db.execute(f"select id, title, license, body_md, {src} from '{DIST}/{t}/*.parquet' "
                                                   "join want using (id)").fetchall():
            note = {"fulltext_nc": " (non-commercial use)",
                    "fulltext_arxiv": " (text from ar5iv, C-UDA: computational use only)" if s == "ar5iv" else ""}.get(t, "")
            out[pid] = f"# {title}\n\nid: {pid} · license: {lic}{note}\n\n{body or ''}"
    return out


def visible(text: str, start: int, end: int, paged: bool) -> bool:
    """is text[start:end] inside what one call shows: a 24,000-character page, of which Inspect keeps the first and
    last 8 KiB; without paging only the first page exists, with paging the page that holds the span"""
    first = (start // PAGE) * PAGE if paged else 0
    if end > first + PAGE:
        return False
    page = text[first: first + PAGE].encode()
    a, b = len(text[first:start].encode()), len(text[first:end].encode())
    return len(page) <= 2 * HALF or b <= HALF or a >= len(page) - HALF


def zones(text: str) -> list:
    """the character ranges a default call (no paging) shows"""
    page = text[:PAGE]
    raw = page.encode()
    if len(raw) <= 2 * HALF:
        return [(0, len(page))]
    head = len(raw[:HALF].decode(errors="ignore"))
    tail = len(page) - len(raw[-HALF:].decode(errors="ignore"))
    return [(0, head), (tail, len(page))]


def main():
    read = [json.loads(line) for line in open(f"{DATA}/read.jsonl")]
    g = gold_v3()
    reg = {json.loads(line)["id"]: json.loads(line)["record_id"] for line in open(f"{DATA}/registry.jsonl")}
    pairs = [(reg[q], p) for q, ps in g.items() for p in ps]
    tx = texts({q["gold"][0] for q in read} | {p for _, p in pairs})

    rows = {"read": [], "registry": []}
    for q in read:
        t = tx.get(q["gold"][0])
        i = t.find(q["evidence"]) if t else -1
        if i < 0 and t:  # same sentence with the spacing normalised
            m = re.search(r"\s+".join(map(re.escape, q["evidence"].split())), t)
            i = m.start() if m else -1
        if i >= 0:
            span = [(i, i + len(q["evidence"]))]
            rows["read"].append((len(t), zones(t), span, [visible(t, a, b, False) for a, b in span],
                                 [visible(t, a, b, True) for a, b in span]))
    for rid, p in pairs:
        t = tx.get(p)
        if not t:
            continue
        span = [(m.start(), m.end()) for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(rid)}(?![A-Za-z0-9])", t, re.I)]
        if span:
            rows["registry"].append((len(t), zones(t), span, [visible(t, a, b, False) for a, b in span],
                                     [visible(t, a, b, True) for a, b in span]))
    for k, rs in rows.items():
        n = len(rs)
        hid = sum(not any(v) for *_, v, _ in rs)
        hid_p = sum(not any(v) for *_, v in rs)
        print(f"{k}: {n} papers with the evidence found; hidden without paging {hid} ({hid / n:.0%}), "
              f"with paging {hid_p} ({hid_p / n:.0%}); median length {sorted(r[0] for r in rs)[n // 2]:,} characters")

    fig, axes = plt.subplots(1, 2, figsize=(TEXT_W, 3.1), sharex=True)
    titles = {"read": "(a) Reading questions: the evidence sentence", "registry": "(b) Registry gold papers: the identifier"}
    for ax, k in zip(axes, ("read", "registry")):
        rs = sorted(rows[k], key=lambda r: r[0])
        lw = 0.5 if len(rs) < 500 else 0.22
        for y, (n, zs, span, vis, _) in enumerate(rs):
            ax.plot([0, min(n, XMAX)], [y, y], color=GREY, linewidth=lw, solid_capstyle="butt", rasterized=True)
            for a, b in zs:
                ax.plot([a, min(b, XMAX)], [y, y], color=GREEN, linewidth=lw * 1.6, alpha=0.55, solid_capstyle="butt",
                        rasterized=True)
            for (a, _), v in zip(span, vis):
                if a < XMAX:
                    ax.scatter([a], [y], s=2.2 if len(rs) < 500 else 1.0, color=GREEN if v else RED, linewidths=0,
                               zorder=3, rasterized=True)
        n = len(rs)
        hid = sum(not any(v) for *_, v, _ in rs)
        ax.set_title(f"{titles[k]}\n{n:,} papers; hidden from a default call: {hid / n:.0%}", loc="left", pad=9,
                     linespacing=1.45)
        ax.axvline(PAGE, color=INK2, linewidth=0.6, linestyle=(0, (3, 2)))
        ax.text(PAGE + 1500, n * 0.99, "24,000 characters: end of one call", fontsize=5.8, color=INK2, va="top",
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.6})
        ax.set_xlim(0, XMAX)
        ax.set_ylim(-1, n)
        ax.set_yticks([])
        ax.spines["left"].set_visible(False)
        ax.set_xticks([0, 20_000, 40_000, 60_000, 80_000, 100_000, 120_000], ["0", "20K", "40K", "60K", "80K", "100K", "120K"])
        ax.set_xlabel("characters from the start of the text the tool returns")
    axes[0].set_ylabel("papers, shortest at the bottom", color=INK2)
    handles = [plt.Line2D([], [], color=GREY, linewidth=2, label="paper text"),
               plt.Line2D([], [], color=GREEN, linewidth=2, alpha=0.6, label="shown by a default call (first and last 8 KiB)"),
               plt.Line2D([], [], marker="o", ls="", color=GREEN, markersize=3, label="evidence the agent sees"),
               plt.Line2D([], [], marker="o", ls="", color=RED, markersize=3, label="evidence hidden")]
    fig.legend(handles=handles, loc="upper center", ncol=4, frameon=False, bbox_to_anchor=(0.5, 1.02), fontsize=6.3)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    left_titles(fig)
    for ext in ("pdf", "png"):
        fig.savefig(f"{OUT}.{ext}", dpi=300 if ext == "png" else None)
    print("wrote", OUT + ".pdf")


if __name__ == "__main__":
    main()
