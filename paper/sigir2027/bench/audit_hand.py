"""Hand check of the language-model layer (2026-12-14): the first 50 papers of the quality-audit sample
(audit_sample.py), as released, i.e. with the organism-aware gene and protein links (audit_regene.py prepare).
A local page: each paper's title and abstract, then every statement, the paper type and every entity link, with
buttons; marks stay in the browser and Export CSV saves them for audit_hand.py score. The judges' verdicts are not
shown (logs/audit/judge_*.jsonl hold them).

    .venv/bin/python audit_hand.py build logs/audit/hand_check_50.html
    .venv/bin/python audit_hand.py score ~/Downloads/summary_hand_check_results.csv
    .venv/bin/python audit_hand.py review logs/audit/hand_check_50_review.md    # the author's written review -> .csv
    .venv/bin/python audit_hand.py judges logs/audit/hand_check_50_review.csv   # against the two judges
"""
import csv
import json
import re
import sys
from collections import Counter

from audit_judge import entity_items

N = 50
SAMPLE, FIXED = "logs/audit/sample200.jsonl", "logs/audit/sample200_genes_fixed.jsonl"


def papers() -> list[dict]:
    fixed = {r["id"]: r["entities"] for r in map(json.loads, open(FIXED))}
    out = []
    for p in [json.loads(line) for line in open(SAMPLE)][:N]:
        ents = dict(p["entities"])
        ents.update(fixed.get(p["id"], {}))  # genes and proteins as released (fix_genes.py)
        items = [{"kind": k, "text": t} for k, t in [("summary", p["tldr"]), ("contribution", p["contribution"])]
                 + [("finding", f) for f in p["findings"] or []] if t]
        items.append({"kind": "paper type", "text": p["paper_type"] or ""})
        for t, e in entity_items(ents):
            ids = ", ".join(f"{k} {v}" for k, v in e.items() if k not in ("name", "mention", "label", "organism", "symbol"))
            items.append({"kind": t if t == "species" else t[:-1], "text": f'"{e.get("mention")}" → {e.get("label")}',
                          "detail": ids + (f", organism {e['organism']}" if e.get("organism") else "")})
        out.append({"n": p["n"], "id": p["id"], "source": p["source"], "title": p["title"], "abstract": p["abstract"],
                    "items": items})
    return out


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Summary hand check</title>
<style>
:root { --bg:#fafaf8; --card:#fff; --ink:#1d1d1b; --muted:#6b6b66; --line:#e3e2dc; --focus:#1f6feb;
        --ok:#1a7f37; --bad:#cf222e; --mid:#9a6700; }
@media (prefers-color-scheme: dark) { :root { --bg:#161615; --card:#1f1f1d; --ink:#ecebe6; --muted:#a3a29b;
        --line:#34332f; --focus:#79b8ff; --ok:#3fb950; --bad:#f85149; --mid:#d29922; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 -apple-system, system-ui, sans-serif; }
header { position:sticky; top:0; z-index:2; background:var(--bg); border-bottom:1px solid var(--line);
         padding:10px 16px; display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
header h1 { font-size:16px; margin:0 8px 0 0; } #progress { color:var(--muted); font-variant-numeric:tabular-nums; }
header .sp { flex:1; }
button { font:inherit; border:1px solid var(--line); background:var(--card); color:var(--ink); border-radius:6px;
         padding:3px 10px; cursor:pointer; }
main { max-width:900px; margin:0 auto; padding:12px 16px 80px; }
.help { color:var(--muted); font-size:13px; }
.paper { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:16px 0; }
.paper h2 { font-size:16px; margin:0 0 2px; } .meta { color:var(--muted); font-size:13px; }
.abs { white-space:pre-wrap; font-size:14px; border-left:3px solid var(--line); padding-left:10px; margin:8px 0 10px; }
.item { display:flex; gap:10px; align-items:flex-start; padding:7px 8px; border-radius:6px; border-left:4px solid transparent; }
.item.focus { outline:2px solid var(--focus); }
.item[data-a=ok] { border-left-color:var(--ok); } .item[data-a=wrong] { border-left-color:var(--bad); }
.item[data-a=contradicts] { border-left-color:var(--mid); }
.kind { flex:0 0 92px; font-size:12px; color:var(--muted); padding-top:2px; }
.body { flex:1; } .detail { font-size:12px; color:var(--muted); }
.btns { display:flex; gap:6px; flex-wrap:wrap; justify-content:flex-end; flex:0 0 auto; }
.btns button.on[data-v=ok] { background:var(--ok); color:#fff; border-color:var(--ok); }
.btns button.on[data-v=wrong] { background:var(--bad); color:#fff; border-color:var(--bad); }
.btns button.on[data-v=contradicts] { background:var(--mid); color:#fff; border-color:var(--mid); }
@media (max-width:640px) { .item { flex-wrap:wrap; } .kind { flex-basis:100%; } }
</style></head><body>
<header><h1>Summary hand check</h1><span id="progress"></span><span class="sp"></span>
<label><input type="checkbox" id="only"> only papers with unmarked items</label><button id="export">Export CSV</button></header>
<main>
<p class="help">Judge every line against the <b>title and abstract only</b> (the model saw nothing else).
<b>Statements</b>: OK if everything it says is in, or follows directly from, the abstract (plain rewording is fine);
<b>adds/overstates</b> if it adds a fact, number, method or conclusion the abstract does not state, or claims more
("proves" for "suggests", causal for correlational); <b>contradicts</b> if it conflicts with the abstract.
<b>Paper type</b>: OK if it is a reasonable label. <b>Entity links</b> ("mention" &rarr; linked concept): OK if the
mention is that kind of entity and the link is the one the paper means (right gene <i>and</i> right organism, right
chemical, disease, species); wrong otherwise. Keys: <b>1</b> OK, <b>2</b> wrong / adds, <b>3</b> contradicts,
<b>j</b>/<b>k</b> next/previous. Marks save in this browser; press Export CSV when done.</p>
<div id="list"></div></main>
<script>
const PAPERS = /*PAPERS*/[];
const KEY = "summary-hand-check-v1";
let marks = {};
try { marks = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(marks)); } catch (e) {} };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const ITEMS = [];
const list = document.getElementById("list");
for (const p of PAPERS) {
  const d = document.createElement("div"); d.className = "paper"; d.id = "p" + p.n;
  d.innerHTML = `<h2>${esc(p.title)}</h2><div class="meta">#${p.n + 1} of ${PAPERS.length} &middot; ${esc(p.id)} &middot; ${esc(p.source)}</div>
    <div class="abs">${esc(p.abstract)}</div>`;
  p.items.forEach((it, i) => {
    const key = `${p.id}|${i}`, stmt = !["paper type"].includes(it.kind) && ["summary","contribution","finding"].includes(it.kind);
    ITEMS.push({key, paper: p, it});
    const m = marks[key] || {};
    const row = document.createElement("div"); row.className = "item"; row.id = "i" + (ITEMS.length - 1);
    if (m.a) row.dataset.a = m.a;
    row.innerHTML = `<div class="kind">${esc(it.kind)}</div><div class="body">${esc(it.text)}${it.detail ? `<div class="detail">${esc(it.detail)}</div>` : ""}</div>
      <div class="btns"><button data-v="ok">OK (1)</button><button data-v="wrong">${stmt ? "adds/overstates" : "wrong"} (2)</button>${stmt ? '<button data-v="contradicts">contradicts (3)</button>' : ""}</div>`;
    const idx = ITEMS.length - 1;
    row.querySelectorAll("button").forEach(b => { if (b.dataset.v === m.a) b.classList.add("on"); b.onclick = e => { e.stopPropagation(); mark(idx, b.dataset.v); }; });
    row.onclick = () => focus(idx, false);
    d.appendChild(row);
  });
  list.appendChild(d);
}
let cur = null;
function focus(i, scroll = true) {
  document.querySelectorAll(".item.focus").forEach(x => x.classList.remove("focus"));
  const r = document.getElementById("i" + i); if (!r) return;
  cur = i; r.classList.add("focus"); if (scroll) r.scrollIntoView({block: "center", behavior: "smooth"});
}
function mark(i, v) {
  const {key} = ITEMS[i];
  if (v === "contradicts" && !document.querySelector(`#i${i} button[data-v=contradicts]`)) return;
  (marks[key] ||= {}).a = v; save();
  const r = document.getElementById("i" + i); r.dataset.a = v;
  r.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  progress(); filter();
  let n = ITEMS.findIndex((x, j) => j > i && !(marks[x.key] || {}).a);
  if (n < 0) n = ITEMS.findIndex(x => !(marks[x.key] || {}).a);
  if (n >= 0) focus(n);
}
function progress() {
  const done = ITEMS.filter(x => (marks[x.key] || {}).a).length;
  const bad = ITEMS.filter(x => ["wrong", "contradicts"].includes((marks[x.key] || {}).a)).length;
  const papers = PAPERS.filter(p => p.items.every((_, i) => (marks[`${p.id}|${i}`] || {}).a)).length;
  document.getElementById("progress").textContent = `${done}/${ITEMS.length} items · ${papers}/${PAPERS.length} papers done · marked wrong: ${bad}`;
}
const only = document.getElementById("only");
function filter() {
  for (const p of PAPERS) document.getElementById("p" + p.n).style.display =
    only.checked && p.items.every((_, i) => (marks[`${p.id}|${i}`] || {}).a) ? "none" : "";
}
only.onchange = filter;
document.addEventListener("keydown", e => {
  if (e.metaKey || e.ctrlKey || e.target.tagName === "INPUT") return;
  if (cur === null) cur = 0;
  if (e.key === "1") mark(cur, "ok"); else if (e.key === "2") mark(cur, "wrong"); else if (e.key === "3") mark(cur, "contradicts");
  else if (e.key === "j" && ITEMS[cur + 1]) focus(cur + 1); else if (e.key === "k" && cur > 0) focus(cur - 1);
});
document.getElementById("export").onclick = () => {
  const q = s => `"${String(s ?? "").replace(/"/g, '""')}"`;
  const rows = [["paper", "item", "kind", "text", "answer"].join(",")].concat(ITEMS.map(x => {
    const i = x.key.split("|")[1];
    return [x.paper.id, i, x.it.kind, x.it.text, (marks[x.key] || {}).a || ""].map(q).join(",");
  }));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.join("\n") + "\n"], {type: "text/csv"}));
  a.download = "summary_hand_check_results.csv"; a.click();
};
progress();
const first = ITEMS.findIndex(x => !(marks[x.key] || {}).a);
if (first >= 0) focus(first, false);
</script></body></html>
"""


def build(out: str):
    ps = papers()
    open(out, "w").write(PAGE.replace("/*PAPERS*/[]", json.dumps(ps).replace("</", "<\\/")))
    c = Counter(it["kind"] for p in ps for it in p["items"])
    print(f"{len(ps)} papers, {sum(c.values())} items: {dict(c)} -> {out}")


def review(path: str):
    """The author's review written out per paper (logs/audit/hand_check_50_review.md, 2026-12-14) -> the CSV that
    Export writes, next to it. Each line names the item ("Finding 2", a quoted entity mention, or a list of gene or
    protein names) and its verdict; every item on the page must get exactly one."""
    ps = papers()
    head, line = re.compile(r"^\*\*#(\d+)\. (.*)\*\*$"), re.compile(
        r"^\* \*\*(?P<kind>[^*:]+?)(?::\*\*|\*\* \((?P<desc>.*?)\):) (?P<v>OK|\*\*(?:adds/overstates|contradicts|wrong)\*\*)")
    verdict = {"OK": "ok", "**adds/overstates**": "wrong", "**contradicts**": "contradicts", "**wrong**": "wrong"}
    ans, bad, p = {}, [], None
    for s in open(path):
        s = s.strip()
        if m := head.match(s):
            p = ps[int(m[1]) - 1]
            assert re.sub(r"\W+", "", m[2]) == re.sub(r"\W+", "", p["title"]), (m[2], p["title"])  # thin spaces, final dot
            continue
        if not s.startswith("* "):
            continue
        m = line.match(s)
        if not m:
            bad.append(s)
            continue
        kind, desc, v = m["kind"].lower(), m["desc"] or "", verdict[m["v"]]
        if kind.startswith("finding "):
            idx = [i for i, it in enumerate(p["items"]) if it["kind"] == "finding"][int(kind.split()[1]) - 1:][:1]
        elif kind in ("summary", "contribution", "paper type"):
            idx = [i for i, it in enumerate(p["items"]) if it["kind"] == kind]
        elif kind in ("genes", "proteins"):  # one line for a list of names
            names = set(re.findall(r"`([^`]+)`", desc.split("→")[0]))
            idx = [i for i, it in enumerate(p["items"]) if it["kind"] == kind[:-1] and it["text"].split('"')[1] in names]
        else:
            mention = re.search(r'"(.+?)"', desc)[1]
            idx = [i for i, it in enumerate(p["items"]) if it["kind"] == kind and it["text"].startswith(f'"{mention}"')
                   and (p["id"], i) not in ans][:1]
        if not idx:
            bad.append(f"#{p['n'] + 1}: {s}")
        for i in idx:
            assert (p["id"], i) not in ans, s
            ans[p["id"], i] = v
    missing = [f"#{p['n'] + 1} {it['kind']}: {it['text'][:60]}" for p in ps for i, it in enumerate(p["items"])
               if (p["id"], i) not in ans]
    print(f"{len(ans)} items answered; review lines not matched: {len(bad)}; page items without an answer: {len(missing)}")
    for s in bad + missing:
        print("  ", s)
    out = path.rsplit(".", 1)[0] + ".csv"
    with open(out, "w", newline="") as f:
        w = csv.writer(f, quoting=csv.QUOTE_ALL)
        w.writerow(["paper", "item", "kind", "text", "answer"])
        for p in ps:
            for i, it in enumerate(p["items"]):
                w.writerow([p["id"], i, it["kind"], it["text"], ans.get((p["id"], i), "")])
    print("->", out)


def judges(path: str):
    """The hand marks (CSV) against each judge on the same items: wrong rates and agreement. Statements and paper
    type from judge_<m>.jsonl, entities by type and mention (genes and proteins from judge2_genes_<m>.jsonl, which
    judged the released links)."""
    hand = {(r["paper"], int(r["item"])): r["answer"] != "ok" for r in csv.DictReader(open(path))}
    ps = papers()
    group = lambda k: ("statements" if k in ("summary", "contribution", "finding") else k if k == "paper type"
                       else "species, disease" if k in ("species", "disease") else "chemical, gene, protein")
    for m in ("glm-5.3", "deepseek-v4.1-flash"):
        js = {}
        for f in (f"logs/audit/judge_{m}.jsonl", f"logs/audit/judge2_genes_{m}.jsonl"):
            for r in filter(lambda r: "verdict" in r, map(json.loads, open(f))):  # failed calls were retried
                v, ents = r["verdict"], {}
                for n, t, mention in re.findall(r'^E(\d+) \((\w+)\): mention "(.*?)" -> ', r["prompt"], re.M):
                    e = next((x for x in v["entities"] if x["item"] == f"E{n}"), {})
                    ents.setdefault((t, mention), []).append(e.get("verdict") not in ("correct", None))
                d = js.setdefault(r["id"], {"ents": {}})
                d["ents"].update({k: x for k, x in ents.items() if (k[0] in ("genes", "proteins")) == ("genes" in f)})
                if "genes" not in f:
                    d["stmts"] = [s.get("verdict") not in ("supported", None) for s in v["statements"]]
                    d["type"] = (v.get("paper_type") or {}).get("verdict") not in ("correct", None)
        c = {}
        for p in ps:
            j, si, used = js[p["id"]], 0, Counter()
            for i, it in enumerate(p["items"]):
                k = it["kind"]
                if group(k) == "statements":
                    jw, si = j["stmts"][si], si + 1
                elif k == "paper type":
                    jw = j["type"]
                else:
                    key = (k if k == "species" else k + "s", it["text"].split('"')[1])
                    jw, used[key] = j["ents"][key][used[key]], used[key] + 1
                g = c.setdefault(group(k), Counter())
                g["n"] += 1; g["hand"] += hand[p["id"], i]; g["judge"] += jw; g["agree"] += hand[p["id"], i] == jw
        print(m)
        for g, x in c.items():
            print(f"  {g:24s} n {x['n']:3d}  wrong: hand {x['hand'] / x['n']:.1%}, judge {x['judge'] / x['n']:.1%};"
                  f" agree {x['agree'] / x['n']:.1%}")


def score(path: str):
    rows = list(csv.DictReader(open(path)))
    by = {}
    for r in rows:
        k = r["kind"] if r["kind"] in ("summary", "contribution", "finding", "paper type") else "entity: " + r["kind"]
        by.setdefault(k, Counter())[r["answer"] or "unmarked"] += 1
    for k, c in sorted(by.items()):
        n = sum(v for a, v in c.items() if a != "unmarked")
        print(f"{k:22s} {dict(c)}  wrong {sum(v for a, v in c.items() if a in ('wrong', 'contradicts')) / max(n, 1):.1%}")


if __name__ == "__main__":
    {"build": build, "review": review, "judges": judges, "score": score}[sys.argv[1]](sys.argv[2])
