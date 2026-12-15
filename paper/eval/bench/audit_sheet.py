"""Hand-check sheet for the first 50 papers of the audit sample: a local HTML file (open it in a
browser, nothing is uploaded). Shows title, abstract and every item the judge sees, without the
judge's verdicts, with OK / Wrong buttons. Progress is kept in the browser; "Download labels" saves
human_labels.json for audit_score.py --human.

    .venv/bin/python audit_sheet.py logs/audit/sample200.jsonl logs/audit/audit_sheet.html
"""
import html
import json
import sys

from audit_judge import entity_items

N = 50

CSS = """
:root { --bg:#fbfaf7; --fg:#1d1d1b; --muted:#6b6b66; --line:#e2e0d9; --card:#fff; --ok:#1f7a4d; --bad:#b3261e; --accent:#2d5bd7; }
@media (prefers-color-scheme: dark) { :root { --bg:#151514; --fg:#ecebe6; --muted:#a3a29b; --line:#33322f; --card:#1e1e1c; --ok:#5fc18f; --bad:#f2867d; --accent:#8aa8ff; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.5 -apple-system, system-ui, sans-serif; }
header { position:sticky; top:0; background:var(--bg); border-bottom:1px solid var(--line); padding:12px 16px; display:flex; gap:12px; align-items:center; flex-wrap:wrap; z-index:2; }
header h1 { font-size:16px; margin:0; flex:1; }
button { font:inherit; border:1px solid var(--line); background:var(--card); color:var(--fg); border-radius:6px; padding:4px 10px; cursor:pointer; }
button.on-ok { background:var(--ok); color:#fff; border-color:var(--ok); }
button.on-bad { background:var(--bad); color:#fff; border-color:var(--bad); }
main { max-width:860px; margin:0 auto; padding:16px; }
.paper { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; margin:0 0 20px; }
.paper h2 { font-size:16px; margin:0 0 4px; }
.meta { color:var(--muted); font-size:13px; margin-bottom:8px; }
.abs { white-space:pre-wrap; font-size:14px; border-left:3px solid var(--line); padding-left:10px; margin:8px 0 12px; }
.item { display:flex; gap:10px; align-items:flex-start; padding:8px 0; border-top:1px solid var(--line); }
.item .txt { flex:1; }
.item .k { color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }
.btns { display:flex; gap:6px; flex-shrink:0; }
.help { color:var(--muted); font-size:13px; max-width:860px; margin:12px auto 0; padding:0 16px; }
"""

JS = """
const KEY = 'tome-audit-labels-v1';
let labels = {};
try { labels = JSON.parse(localStorage.getItem(KEY) || '{}'); } catch (e) {}
function save() { try { localStorage.setItem(KEY, JSON.stringify(labels)); } catch (e) {} count(); }
function paint(b) {
  const v = (labels[b.dataset.id] || {})[b.dataset.item];
  b.classList.toggle('on-ok', b.dataset.v === 'ok' && v === 'ok');
  b.classList.toggle('on-bad', b.dataset.v === 'wrong' && v === 'wrong');
}
function count() {
  const items = document.querySelectorAll('.item').length;
  let done = 0; for (const id in labels) done += Object.keys(labels[id]).length;
  document.getElementById('progress').textContent = done + ' of ' + items + ' items checked';
}
document.addEventListener('click', e => {
  const b = e.target.closest('button[data-v]'); if (!b) return;
  const l = labels[b.dataset.id] = labels[b.dataset.id] || {};
  l[b.dataset.item] = l[b.dataset.item] === b.dataset.v ? undefined : b.dataset.v;
  if (l[b.dataset.item] === undefined) delete l[b.dataset.item];
  save();
  document.querySelectorAll(`button[data-id="${b.dataset.id}"][data-item="${b.dataset.item}"]`).forEach(paint);
});
document.getElementById('dl').onclick = () => {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(labels, null, 1)], {type: 'application/json'}));
  a.download = 'human_labels.json'; a.click();
};
document.querySelectorAll('button[data-v]').forEach(paint); count();
"""


def item_row(pid: str, item: str, kind: str, text: str) -> str:
    btn = lambda v, label: f'<button data-id="{html.escape(pid)}" data-item="{item}" data-v="{v}">{label}</button>'
    return (f'<div class="item"><div class="txt"><div class="k">{item} · {html.escape(kind)}</div>{text}</div>'
            f'<div class="btns">{btn("ok", "OK")}{btn("wrong", "Wrong")}</div></div>')


def paper_card(p: dict) -> str:
    rows = []
    stmts = [("summary", p["tldr"]), ("contribution", p["contribution"])] + [("finding", f) for f in p["findings"]]
    for i, (kind, t) in enumerate(s for s in stmts if s[1]):
        rows.append(item_row(p["id"], f"S{i + 1}", kind, html.escape(t)))
    rows.append(item_row(p["id"], "T", "paper type", html.escape(p["paper_type"] or "")))
    for i, (t, e) in enumerate(entity_items(p["entities"])):
        org = f", {html.escape(e['organism'])}" if e.get("organism") else ""
        ids = ", ".join(f"{k}={v}" for k, v in e.items() if k not in ("name", "mention", "label", "organism", "symbol"))
        rows.append(item_row(p["id"], f"E{i + 1}", t,
                             f'“{html.escape(str(e.get("mention")))}” → <b>{html.escape(str(e.get("label")))}</b>'
                             f' <span class="meta">({html.escape(ids)}{org})</span>'))
    return (f'<section class="paper"><h2>{p["n"] + 1}. {html.escape(p["title"] or "")}</h2>'
            f'<div class="meta">{html.escape(p["id"])} · {html.escape(p["source"])}</div>'
            f'<div class="abs">{html.escape(p["abstract"] or "")}</div>{"".join(rows)}</section>')


def main(src: str, out: str):
    papers = [json.loads(l) for l in open(src)][:N]
    body = "".join(paper_card(p) for p in papers)
    help_text = ("Judge each item against the title and abstract only. Statements: Wrong if they add or "
                 "overstate anything the abstract does not say. Paper type: Wrong if clearly off. Links: Wrong if "
                 "the linked concept is not what the paper means (other gene, other organism, other chemical), or "
                 "the mention is not that kind of thing. Your clicks are saved in this browser; press "
                 "Download labels when done.")
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>Quality Check</title><style>{CSS}</style></head><body>'
            f'<header><h1>Quality check · 50 papers</h1><span id="progress" class="meta"></span>'
            f'<button id="dl">Download labels</button></header><p class="help">{help_text}</p><main>{body}</main>'
            f'<script>{JS}</script></body></html>')
    open(out, "w").write(page)
    print(f"wrote {out}: {len(papers)} papers")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
