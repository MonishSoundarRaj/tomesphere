"""Hand-check sheet for 50 reading questions (30 biomedical, 20 arXiv, seeded): a local HTML file, nothing is uploaded.
Each question shows its options with the gold answer marked, and the passage of the paper's full text around the
evidence sentence (highlighted), with two OK / Wrong checks:
  A  the passage supports the marked answer, and no other option is also right
  Q  the question is clear, and specific enough that one paper answers it
Progress is kept in the browser; "Download labels" saves read_labels.json ({question id: {"A": "ok"|"wrong", ...}}).
Uses the CSS and click handling of audit_sheet.py.

    .venv/bin/python tomebench/read_sheet.py logs/audit/read_sheet.html
"""
import html
import json
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from audit_sheet import CSS, JS, item_row  # noqa: E402
from common import OUT, connect, read_jsonl  # noqa: E402

N = {"bio": 30, "arxiv": 20}
SEED = 20261127
CONTEXT = 900  # characters of body text on each side of the evidence sentence

EXTRA_CSS = """
.q { font-weight:600; margin:0 0 8px; }
ol.opts { margin:0 0 10px; padding-left:22px; }
ol.opts li.gold { font-weight:600; color:var(--ok); }
.ctx { white-space:pre-wrap; font-size:13.5px; border-left:3px solid var(--line); padding-left:10px; margin:8px 0 12px;
       max-height:340px; overflow:auto; }
mark { background:#fff1a8; color:inherit; padding:0 1px; }
@media (prefers-color-scheme: dark) { mark { background:#5b4d00; } }
a { color:var(--accent); }
"""


def url_of(pid: str, source: str) -> str:
    if pid.startswith("PMC"):
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{pid}/"
    if source == "arxiv" or re.match(r"^\d{4}\.\d{4,5}$", pid):
        return f"https://arxiv.org/abs/{pid}"
    return f"https://doi.org/{pid}"


def passage(body: str, evidence: str) -> str | None:
    """The body around the evidence sentence, evidence wrapped in <mark>; matching ignores whitespace and punctuation."""
    words = re.findall(r"[A-Za-z0-9%.]+", evidence)
    if not words:
        return None
    m = re.search(r"[^A-Za-z0-9%.]+".join(re.escape(w) for w in words), body)
    if not m:
        return None
    a, b = max(0, m.start() - CONTEXT), min(len(body), m.end() + CONTEXT)
    return ("…" if a else "") + html.escape(body[a:m.start()]) + "<mark>" + html.escape(m.group(0)) + "</mark>" \
        + html.escape(body[m.end():b]) + ("…" if b < len(body) else "")


def card(n: int, q: dict, source: str, ctx: str | None) -> str:
    opts = "".join(f'<li class="{"gold" if chr(65 + i) == q["target"] else ""}">{html.escape(o)}'
                   f'{" ✓" if chr(65 + i) == q["target"] else ""}</li>' for i, o in enumerate(q["options"]))
    pid = q["gold"][0]
    body = ctx or f'<i>Evidence sentence not found in the text; it reads:</i> {html.escape(q["evidence"])}'
    return (f'<section class="paper"><h2>{n}. {html.escape(q["paper_title"] or "")}</h2>'
            f'<div class="meta">{html.escape(q["id"])} · <a href="{url_of(pid, source)}" target="_blank" rel="noopener">'
            f'{html.escape(pid)}</a></div>'
            f'<p class="q">{html.escape(q["question"])}</p><ol class="opts" type="A">{opts}</ol>'
            f'<div class="ctx">{body}</div>'
            + item_row(q["id"], "A", "answer", "The passage supports the ✓ answer, and no other option is also right.")
            + item_row(q["id"], "Q", "question", "The question is clear, and specific enough that one paper answers it.")
            + "</section>")


def main(out: str):
    qs = read_jsonl(f"{OUT}/read.jsonl")
    rng = random.Random(SEED)
    pick = []
    for dom, k in N.items():
        pick += rng.sample([q for q in qs if q["domain"] == dom], k)
    pick.sort(key=lambda q: q["id"])
    con = connect()
    ids = [q["gold"][0] for q in pick]
    bodies = {pid: (src, body) for t in ("fulltext", "fulltext_arxiv")
              for pid, src, body in con.execute(f"select id, source, body_md from {t} where id in (select unnest(?))",
                                                [ids]).fetchall()}
    cards, missing = [], 0
    for n, q in enumerate(pick, 1):
        src, body = bodies.get(q["gold"][0], ("", ""))
        ctx = passage(body or "", q["evidence"])
        missing += ctx is None
        cards.append(card(n, q, src, ctx))
    help_text = ("Each question was written by a model from the paper's results section. Read the passage (the "
                 "highlighted sentence is the one the answer came from; the paper link opens the full text). "
                 "A: Wrong if the passage does not support the ✓ answer, or another option is also right. "
                 "Q: Wrong if the question is unclear, or so generic that many papers could answer it. Your clicks "
                 "are saved in this browser; press Download labels when done and send me read_labels.json.")
    js = JS.replace("tome-audit-labels-v1", "tome-read-labels-v1").replace("human_labels.json", "read_labels.json")
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Reading Questions Check</title><style>{CSS}{EXTRA_CSS}</style></head><body>'
            f'<header><h1>Reading questions · 50</h1><span id="progress" class="meta"></span>'
            f'<button id="dl">Download labels</button></header><p class="help">{help_text}</p><main>{"".join(cards)}</main>'
            f'<script>{js}</script></body></html>')
    open(out, "w").write(page)
    print(f"wrote {out}: {len(pick)} questions ({', '.join(f'{k} {d}' for d, k in N.items())}); "
          f"evidence not located in the text for {missing}")


if __name__ == "__main__":
    main(sys.argv[1])
