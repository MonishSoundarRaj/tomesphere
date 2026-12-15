"""Hand check of the gold sets (2026-12-14), for reviewers who asked whether gold built from the snapshot's own links
and reference parsing scores true answers as wrong. A page for the author to mark:

  A  random submissions the gold scored wrong in the main runs (six models; full text, title/abstract and Europe PMC,
     20 drawn per tool set and family, seed 20261214), leaving out those Europe PMC's own data already confirm
     (adjudicate.py): does the paper cite the record (registry) or both papers (biomedical cite)? The page does not say
     which tool set submitted a paper.
  B  40 random biomedical cite gold edges found only in our parsed reference lists (cite_gold_refcheck.py): is the
     reference entry the cited paper?

    .venv/bin/python tomebench/pool_hand_check.py
    .venv/bin/python tomebench/pool_hand_check.py evidence   # adds each Part A paper's full XML (Europe PMC)
Writes logs/diag/pool_hand_check_items.jsonl and logs/diag/pool_hand_check.html (Export saves the marks as a CSV).
"""
import json
import os
import random
import re
import sys
import time
from collections import defaultdict

import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST  # noqa: E402
from paper_table import BIO, lane  # noqa: E402
from report import BENCH, DATA, answer, best_log, collection, gold_v3  # noqa: E402
from tasks import to_release  # noqa: E402

sys.path.insert(0, os.path.abspath(f"{DIST}/.."))
from pdb_hand_check import clean, context, mentions, paper_url  # noqa: E402

SEED, PER_SET, N_EDGES = 20261214, 20, 40
MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
SETS = {"fta": "full text", "off": "title/abstract", "open": "Europe PMC"}
OUT_ITEMS, OUT_PAGE = f"{BENCH}/logs/diag/pool_hand_check_items.jsonl", f"{BENCH}/logs/diag/pool_hand_check.html"


def words(s: str) -> set:
    return set(re.findall(r"[a-z]{4,}", (s or "").lower()))


def pool(task: str, gold: dict, keep) -> dict:
    """(question, paper the gold scored wrong) -> the tool sets that submitted it, over the main runs"""
    out = defaultdict(set)
    for m in MODELS:
        for b in SETS:
            log = best_log(lane(m, b, task), task)
            for x in (log.samples if log else None) or []:
                if x.id not in gold or not x.scores or not keep(x.id):
                    continue
                for p in {to_release(a) for a in answer(x).split(",") if a}:
                    if p in collection() and p not in gold[x.id]:
                        out[x.id, p].add(b)
    return out


def draw(pairs: dict, confirmed: dict, rng: random.Random) -> list:
    """PER_SET pairs per tool set, none twice, none that Europe PMC's data confirm"""
    left = {k: v for k, v in pairs.items() if k[1] not in confirmed.get(k[0], [])}
    taken = []
    for b in SETS:
        cand = sorted(k for k, v in left.items() if b in v and k not in taken)
        taken += rng.sample(cand, min(PER_SET, len(cand)))
    return taken


def ref_match(refs: list, p: dict) -> list:
    """the reference entries that name paper p (its DOI or PMID, or half of its title's longer words), best first"""
    tw, out = words(p["title"]), []
    for r in refs or []:
        text = r.get("text") or ""
        by_id = ((p["doi"] and ((r.get("doi") or "").lower() == p["doi"] or p["doi"] in text.lower()))
                 or (p["pmid"] and str(r.get("pmid") or "") == str(p["pmid"])))
        ov = len(tw & words(text)) / max(1, len(tw))
        if by_id or ov >= 0.5:
            out.append((bool(by_id), ov, " ".join(text.split())[:400]))
    return [{"text": t, "by_id": i, "overlap": round(o, 2)} for i, o, t in sorted(out, reverse=True)[:2]]


def main():
    rng = random.Random(SEED)
    reg_q = {q["id"]: q for q in map(json.loads, open(f"{DATA}/registry.jsonl"))}
    cite_q = {q["id"]: q for q in map(json.loads, open(f"{DATA}/cite.jsonl"))}
    g_reg, g_cite = gold_v3(), {k: q["gold"] for k, q in cite_q.items()}
    conf = json.load(open(f"{BENCH}/logs/diag/adjudicate.json"))
    p_reg = pool("registry", g_reg, lambda q: True)
    p_cite = pool("cite", g_cite, lambda q: q in BIO)
    items = [{"section": "A", "family": "registry", "question": q, "paper": p, "sets": sorted(p_reg[q, p])}
             for q, p in draw(p_reg, conf["registry"]["confirmed"], rng)]
    items += [{"section": "A", "family": "cite", "question": q, "paper": p, "sets": sorted(p_cite[q, p])}
              for q, p in draw(p_cite, conf["cite_bio"]["confirmed"], rng)]
    print(f"pooled wrong-scored pairs: registry {len(p_reg)}, biomedical cite {len(p_cite)}")

    c = duckdb.connect()
    c.execute("create temp table e(g varchar, cited varchar, q varchar)")
    c.executemany("insert into e values (?,?,?)", sorted({(g, q[k], q["id"]) for q in cite_q.values() if q["domain"] == "bio"
                                                           for g in q["gold"] for k in ("paper_a", "paper_b")}))
    edges = c.sql(f"""select e.g, e.cited, any_value(e.q) from e join read_parquet('{DIST}/citations/*.parquet') x
                      on x.citing_id = e.g and x.cited_id = e.cited where x.from_references and not x.from_openalex
                      group by 1, 2 order by 1, 2""").fetchall()
    items += [{"section": "B", "family": "cite", "question": q, "paper": g, "cited": cd}
              for g, cd, q in rng.sample(edges, N_EDGES)]

    want = {i["paper"] for i in items} | {i["cited"] for i in items if "cited" in i} | \
           {cite_q[i["question"]][k] for i in items if i["family"] == "cite" for k in ("paper_a", "paper_b")}
    c.execute("create temp table want(id varchar)")
    c.executemany("insert into want values (?)", [(p,) for p in sorted(want)])
    meta = {r[0]: {"title": r[1] or "", "abstract": r[2] or "", "authors": r[3] or [], "date": r[4] or "",
                   "doi": (r[5] or "").lower(), "pmid": r[6] or ""}
            for r in c.sql(f"""select id, title, abstract, authors, date, doi, pmid from read_parquet('{DIST}/papers/*.parquet')
                               join want using (id)""").fetchall()}
    files = [f"{DIST}/{t}/{x}" for t in ("fulltext", "fulltext_nc", "fulltext_arxiv")
             for x in sorted(os.listdir(f"{DIST}/{t}")) if x.endswith(".parquet")]
    ft = {r[0]: (r[1], r[2]) for r in c.sql(f"""select f.id, concat_ws(' ', f.title, f.abstract, f.body_md,
                                                 f.tables::varchar, f.figures::varchar), f."references"
                                                 from read_parquet({files!r}, union_by_name = true) f join want using (id)""").fetchall()}
    short = lambda pid: {"id": pid, "url": paper_url(pid), "title": meta.get(pid, {}).get("title", ""),  # noqa: E731
                         "by": ", ".join(meta.get(pid, {}).get("authors", [])[:3]), "date": meta.get(pid, {}).get("date", "")[:10]}
    for n, it in enumerate(items, 1):
        it["n"], q, pid = n, it["question"], it["paper"]
        it["citing"] = short(pid)
        text, refs = ft.get(pid, ("", None))
        it["has_text"] = bool(text)
        if it["section"] == "A" and it["family"] == "registry":
            r = reg_q[q]
            rid = r["record_id"]
            it["record"] = {"id": rid, "title": r.get("registry_title", ""),
                            "url": f"https://clinicaltrials.gov/study/{rid}" if rid.startswith("NCT")
                            else f"https://www.rcsb.org/structure/{rid}"}
            ref_text = " ".join(x.get("text") or "" for x in refs or [])
            pos = mentions(text + " " + ref_text, rid)
            it["contexts"] = [context(text + " " + ref_text, p) for p in pos[:3]]
            it["mentions"] = len(pos)
        else:
            cited = [it["cited"]] if it["section"] == "B" else [cite_q[q]["paper_a"], cite_q[q]["paper_b"]]
            it["cited_papers"] = [dict(short(cd), matches=ref_match(refs, meta.get(cd, {"title": "", "doi": "", "pmid": ""})))
                                  for cd in cited]
            it["n_refs"] = len(refs or [])
        if not text:
            it["abstract"] = clean(meta.get(pid, {}).get("abstract", ""))[:1500]

    with open(OUT_ITEMS, "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    page = [{k: v for k, v in it.items() if k != "sets"} for it in items]  # the page does not show the tool set
    open(OUT_PAGE, "w").write(PAGE.replace("/*ITEMS*/[]", json.dumps(page).replace("</", "<\\/")))
    cnt = defaultdict(int)
    for it in items:
        cnt[it["section"], it["family"]] += 1
    print(dict(cnt), "| no text in the release:", sum(not i["has_text"] for i in items), "->", OUT_PAGE)


EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
XML_CACHE = f"{BENCH}/logs/diag/pool_hand_check_xml"
WHERE = [("table-wrap", "table"), ("fig", "figure"), ("supplementary-material", "supplementary file"),
         ("ref-list", "reference list"), ("abstract", "abstract"), ("front", "front matter"), ("back", "back matter")]


def fetch_xml(pid: str) -> str | None:
    """the paper's full-text XML from Europe PMC (PMC articles, and the preprints it holds in full), cached"""
    import httpx  # noqa: PLC0415

    os.makedirs(XML_CACHE, exist_ok=True)
    path = f"{XML_CACHE}/{pid.replace('/', '_')}.xml"
    if os.path.exists(path):
        return open(path).read() or None
    client = httpx.Client(timeout=90, headers={"User-Agent": "tomesphere-bench (gold hand check)"})

    class http:  # noqa: N801  a GET that waits and retries on timeouts and server errors
        @staticmethod
        def get(url, params=None):
            for attempt in range(5):
                try:
                    r = client.get(url, params=params)
                    if r.status_code < 500:
                        return r
                except httpx.HTTPError:
                    pass
                time.sleep(3 * (attempt + 1))
            return httpx.Response(599)
    key = pid
    if not pid.startswith("PMC"):  # a DOI: find the record Europe PMC keeps for it
        r = http.get(f"{EPMC}/search", params={"query": f'DOI:"{pid}"', "format": "json", "resultType": "lite"})
        hits = r.json().get("resultList", {}).get("result", []) if r.status_code == 200 else []
        hit = next((h for h in hits if h.get("pmcid")), None) or next((h for h in hits if h.get("source") == "PPR"), None)
        key = (hit or {}).get("pmcid") or (hit or {}).get("id")
    text = ""
    if key:
        r = http.get(f"{EPMC}/{key}/fullTextXML")
        text = r.text if r.status_code == 200 and r.text.lstrip().startswith("<") else ""
    open(path, "w").write(text)
    time.sleep(0.4)
    return text or None


def xml_mentions(xml: str, code: str) -> list:
    """every element of the paper whose text or link names the identifier, deepest first, with where it sits"""
    import xml.etree.ElementTree as ET  # noqa: PLC0415

    root = ET.fromstring(xml)
    parent = {c: p for p in root.iter() for c in p}
    pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(code)}(?![A-Za-z0-9])", re.I)
    hits = [e for e in root.iter() if pat.search(" ".join([*(e.itertext()), *e.attrib.values()]))]
    deepest = [e for e in hits if not any(c in hits for c in e.iter() if c is not e)]
    out = []
    for e in deepest:
        where, a = "text", e
        while a is not None:
            tag = a.tag.split("}")[-1]
            hit = next((w for t, w in WHERE if t == tag), None)
            if hit:
                where = hit
                break
            a = parent.get(a)
        text = " ".join(" ".join([*(e.itertext()), *(v for v in e.attrib.values() if pat.search(v))]).split())
        m = pat.search(text)
        lo = max(0, m.start() - 260) if m else 0
        out.append({"where": where, "text": ("..." if lo else "") + text[lo: lo + 560]})
    return out[:4]


def xml_refs(xml: str, cited: list) -> tuple[int, list]:
    """the reference-list entries that name each cited paper (its DOI, PMID or PMCID, or half its title's longer words)"""
    import xml.etree.ElementTree as ET  # noqa: PLC0415

    root = ET.fromstring(xml)
    refs = [r for r in root.iter() if r.tag.split("}")[-1] == "ref"]
    out = []
    for c in cited:
        found = []
        for r in refs:
            text = " ".join(" ".join(r.itertext()).split())
            ids = {(x.text or "").strip().lower() for x in r.iter() if x.tag.split("}")[-1] == "pub-id"}
            by_id = bool({c["doi"], c["pmid"], c["pmcid"].lower()} & ids - {""}) or (c["doi"] and c["doi"] in text.lower())
            ov = len(words(c["title"]) & words(text)) / max(1, len(words(c["title"])))
            if by_id or ov >= 0.5:
                found.append({"text": text[:400], "by_id": by_id, "overlap": round(ov, 2)})
        out.append(sorted(found, key=lambda f: (f["by_id"], f["overlap"]), reverse=True)[:2])
    return len(refs), out


def evidence():
    """add what each Part A paper's full XML says (Europe PMC) to the items, and rebuild the page"""
    items = [json.loads(line) for line in open(OUT_ITEMS)]
    cited_ids = sorted({cp["id"] for it in items if it["section"] == "A" and it["family"] == "cite" for cp in it["cited_papers"]})
    db = duckdb.connect()
    db.execute("create temp table want(id varchar)")
    db.executemany("insert into want values (?)", [(p,) for p in cited_ids])
    meta = {r[0]: {"title": r[1] or "", "doi": (r[2] or "").lower(), "pmid": r[3] or "", "pmcid": r[4] or ""}
            for r in db.execute(f"select id, title, doi, pmid, pmcid from '{DIST}/papers/*.parquet' join want using (id)").fetchall()}
    n_xml = 0
    for it in items:
        if it["section"] != "A":
            continue
        xml = fetch_xml(it["paper"])
        it["xml"] = {"available": bool(xml)}
        if not xml:
            continue
        n_xml += 1
        try:
            if it["family"] == "registry":
                it["xml"]["mentions"] = xml_mentions(xml, it["record"]["id"])
            else:
                it["xml"]["n_refs"], it["xml"]["refs"] = xml_refs(xml, [meta[cp["id"]] for cp in it["cited_papers"]])
        except Exception as e:  # noqa: BLE001
            it["xml"] = {"available": False, "error": str(e)[:100]}
    with open(OUT_ITEMS, "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    page = [{k: v for k, v in it.items() if k != "sets"} for it in items]
    open(OUT_PAGE, "w").write(PAGE.replace("/*ITEMS*/[]", json.dumps(page).replace("</", "<\\/")))
    reg = [i for i in items if i["section"] == "A" and i["family"] == "registry" and i["xml"].get("available")]
    print(f"Part A papers with full XML: {n_xml} of {sum(i['section'] == 'A' for i in items)}; registry papers whose XML "
          f"names the record: {sum(bool(i['xml'].get('mentions')) for i in reg)} of {len(reg)}")


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Gold set hand check</title>
<style>
:root { --bg:#fafaf8; --card:#fff; --ink:#1d1d1b; --muted:#6b6b66; --line:#e3e2dc; --mark:#ffe27a; --cue:#1f6feb;
        --yes:#1a7f37; --no:#cf222e; --unsure:#9a6700; }
@media (prefers-color-scheme: dark) { :root { --bg:#161615; --card:#1f1f1d; --ink:#ecebe6; --muted:#a3a29b; --line:#34332f;
        --mark:#7a5d00; --cue:#79b8ff; --yes:#3fb950; --no:#f85149; --unsure:#d29922; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 -apple-system, system-ui, sans-serif; }
header { position:sticky; top:0; z-index:2; background:var(--bg); border-bottom:1px solid var(--line); padding:10px 16px;
         display:flex; flex-wrap:wrap; gap:10px; align-items:center; }
header h1 { font-size:16px; margin:0 8px 0 0; } #progress { color:var(--muted); font-variant-numeric:tabular-nums; }
header .sp { flex:1; }
button { font:inherit; border:1px solid var(--line); background:var(--card); color:var(--ink); border-radius:6px;
         padding:5px 12px; cursor:pointer; }
main { max-width:880px; margin:0 auto; padding:12px 16px 80px; }
.help { color:var(--muted); font-size:13px; margin:4px 0 14px; } h2 { font-size:15px; margin:26px 0 4px; }
.card { background:var(--card); border:1px solid var(--line); border-left:4px solid var(--line); border-radius:8px;
        padding:12px 14px; margin:12px 0; }
.card.focus { outline:2px solid var(--cue); }
.card[data-a=yes] { border-left-color:var(--yes); } .card[data-a=no] { border-left-color:var(--no); }
.card[data-a=unsure] { border-left-color:var(--unsure); }
.n { color:var(--muted); font-variant-numeric:tabular-nums; margin-right:6px; }
.q { font-weight:600; } .meta { font-size:13px; color:var(--muted); } a { color:var(--cue); }
.ctx { white-space:pre-wrap; font:13px/1.45 ui-monospace, Menlo, monospace; background:var(--bg); border:1px solid var(--line);
       border-radius:6px; padding:8px 10px; margin:6px 0; overflow-wrap:anywhere; }
.lbl { font-size:12px; color:var(--muted); margin-top:8px; }
mark { background:var(--mark); color:inherit; font-weight:700; padding:0 1px; }
.xml { font-size:13px; margin-top:8px; padding:4px 8px; border-left:3px solid var(--cue); }
.row { display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-top:10px; }
.row button.on[data-v=yes] { background:var(--yes); color:#fff; border-color:var(--yes); }
.row button.on[data-v=no] { background:var(--no); color:#fff; border-color:var(--no); }
.row button.on[data-v=unsure] { background:var(--unsure); color:#fff; border-color:var(--unsure); }
.row input { flex:1; min-width:160px; font:inherit; padding:5px 8px; border:1px solid var(--line); border-radius:6px;
             background:var(--bg); color:var(--ink); }
</style></head><body>
<header><h1>Gold set hand check</h1><span id="progress"></span><span class="sp"></span>
<label><input type="checkbox" id="only"> only unmarked</label><button id="export">Export CSV</button></header>
<main>
<p class="help"><b>Part A</b>: an agent submitted this paper and the gold says it is wrong. Is the gold wrong?
<b>Registry</b> (as the question defines it): <b>yes</b> if the paper cites the record's identifier anywhere. Our text
never has it (that is why the gold says no), so open the paper and search its page (&#8984;F) for the identifier,
tables and figure legends included. <b>Cite</b>: <b>yes</b> if the paper's reference list includes <b>both</b> cited
papers; entries found in our parsed list are shown, otherwise check the paper's references. <b>Part B</b>: is the
reference entry the cited paper? Each Part A card also shows what the paper's full XML from Europe PMC holds (text,
tables, figure legends, links, references); read it and mark. Supplementary files are not searched. Keys: <b>y</b> yes, <b>n</b> no, <b>u</b> unsure,
<b>j</b>/<b>k</b> next/previous. Marks save in this browser; press Export CSV when done.</p>
<div id="list"></div></main>
<script>
const ITEMS = /*ITEMS*/[];
const KEY = "gold-hand-check-v1";
let marks = {};
try { marks = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) {}
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(marks)); } catch (e) {} };
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const paper = p => `<a href="${esc(p.url)}" target="_blank" rel="noopener">${esc(p.id)}</a> ${esc(p.title)}
  <span class="meta">${esc(p.by)}${p.date ? " · " + esc(p.date) : ""}</span>`;
const hl = (t, code) => esc(t).replace(new RegExp(`(${code.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"), "<mark>$1</mark>");
function xmlReg(it) {
  if (!it.xml) return "";
  if (!it.xml.available) return `<div class="xml">Full XML not available from Europe PMC: open the paper.</div>`;
  if (!it.xml.mentions.length) return `<div class="xml"><b>Paper's full XML (Europe PMC):</b> ${esc(it.record.id)} appears nowhere in its text, tables, figure legends, links or references (supplementary files not searched).</div>`;
  return `<div class="xml"><b>Paper's full XML (Europe PMC):</b> ${it.xml.mentions.length} place${it.xml.mentions.length === 1 ? "" : "s"}</div>` +
    it.xml.mentions.map(m => `<div class="lbl">in the ${esc(m.where)}</div><div class="ctx">${hl(m.text, it.record.id)}</div>`).join("");
}
function xmlRef(it, i) {
  if (!it.xml || it.section !== "A") return "";
  if (!it.xml.available) return `<div class="xml">Full XML not available from Europe PMC: open the paper.</div>`;
  const r = (it.xml.refs || [])[i] || [];
  if (!r.length) return `<div class="xml"><b>Paper's full XML:</b> no entry names this paper among its ${it.xml.n_refs} references.</div>`;
  return `<div class="xml"><b>Paper's full XML</b> (${it.xml.n_refs} references):</div>` + r.map(m => `<div class="ctx">${esc(m.text)}</div><div class="meta">${m.by_id ? "entry carries its DOI, PMID or PMCID" : "title words match " + Math.round(m.overlap * 100) + "%"}</div>`).join("");
}
const HEAD = {"A registry": "A1. Registry submissions scored wrong: does the paper cite this record?",
              "A cite": "A2. Biomedical cite submissions scored wrong: does the paper cite both papers?",
              "B cite": "B. Gold citations found only in our parsed reference lists: is the entry the cited paper?"};
const list = document.getElementById("list");
let section = "";
for (const it of ITEMS) {
  const s = `${it.section} ${it.family}`;
  if (s !== section) { section = s; const h = document.createElement("h2"); h.textContent = HEAD[s]; list.appendChild(h); }
  let body = "";
  if (it.record) {
    body = `<div class="q"><span class="n">#${it.n}</span>Record <a href="${esc(it.record.url)}" target="_blank" rel="noopener">${esc(it.record.id)}</a>: ${esc(it.record.title)}</div>
      <div class="lbl">Submitted paper</div><div>${paper(it.citing)}</div>
      <div class="lbl">${it.has_text ? (it.mentions ? `${it.mentions} mention${it.mentions === 1 ? "" : "s"} of ${esc(it.record.id)} in our text` : `${esc(it.record.id)} is not in our text or references: open the paper and search its page for it`) : "no text in the release: open the paper"}</div>
      ${(it.contexts || []).map(c => `<div class="ctx">${hl(c.text, it.record.id)}</div>` + (c.header ? `<div class="meta">table header: ${esc(c.header)}</div>` : "")).join("")}
      ${xmlReg(it)}`;
  } else {
    const cited = it.cited_papers.map((c, i) => `<div class="lbl">${it.section === "B" ? "Cited paper" : "Cited paper " + "AB"[i]}</div><div>${paper(c)}</div>
      ${c.matches.length ? c.matches.map(m => `<div class="ctx">${esc(m.text)}</div><div class="meta">${m.by_id ? "entry carries its DOI or PMID" : "title words match " + Math.round(m.overlap * 100) + "%"}</div>`).join("")
        : `<div class="ctx">${it.has_text ? "no matching entry in its " + it.n_refs + " parsed references" : "no text in the release: open the paper"}</div>`}
      ${xmlRef(it, i)}`).join("");
    body = `<div class="q"><span class="n">#${it.n}</span>${it.section === "B" ? "Citing paper (gold)" : "Submitted paper"}</div><div>${paper(it.citing)}</div>${cited}`;
  }
  if (it.abstract) body += `<div class="lbl">Abstract</div><div class="ctx">${esc(it.abstract)}</div>`;
  const m = marks[it.n] || {};
  const d = document.createElement("div");
  d.className = "card"; d.id = "c" + it.n; if (m.a) d.dataset.a = m.a;
  d.innerHTML = body + `<div class="row"><button data-v="yes">yes (y)</button><button data-v="no">no (n)</button>
    <button data-v="unsure">unsure (u)</button><input placeholder="note (optional)" value="${esc(m.note || "")}"></div>`;
  d.querySelectorAll("button").forEach(b => { if (b.dataset.v === m.a) b.classList.add("on"); b.onclick = () => mark(it.n, b.dataset.v); });
  d.querySelector("input").oninput = e => { (marks[it.n] ||= {}).note = e.target.value; save(); };
  d.onclick = () => focus(it.n, false);
  list.appendChild(d);
}
let cur = null;
function focus(n, scroll = true) {
  document.querySelectorAll(".card.focus").forEach(c => c.classList.remove("focus"));
  const c = document.getElementById("c" + n); if (!c) return;
  cur = n; c.classList.add("focus"); if (scroll) c.scrollIntoView({block: "center", behavior: "smooth"});
}
function mark(n, v) {
  (marks[n] ||= {}).a = v; save();
  const c = document.getElementById("c" + n); c.dataset.a = v;
  c.querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.v === v));
  progress(); filter();
  const next = ITEMS.find(i => i.n > n && !(marks[i.n] || {}).a) || ITEMS.find(i => !(marks[i.n] || {}).a);
  if (next) focus(next.n);
}
function progress() {
  const part = s => ITEMS.filter(i => `${i.section} ${i.family}` === s);
  const done = s => part(s).filter(i => (marks[i.n] || {}).a).length;
  document.getElementById("progress").textContent = Object.keys(HEAD).map(s => `${s.split(" ")[0]}${s.endsWith("registry") ? "1" : s.startsWith("A") ? "2" : ""} ${done(s)}/${part(s).length}`).join(" · ");
}
const only = document.getElementById("only");
function filter() { for (const i of ITEMS) document.getElementById("c" + i.n).style.display = only.checked && (marks[i.n] || {}).a ? "none" : ""; }
only.onchange = filter;
document.addEventListener("keydown", e => {
  if (e.target.tagName === "INPUT" || e.metaKey || e.ctrlKey) return;
  const k = e.key.toLowerCase();
  if (cur === null) cur = ITEMS[0].n;
  if (k === "y") mark(cur, "yes"); else if (k === "n") mark(cur, "no"); else if (k === "u") mark(cur, "unsure");
  else if (k === "j" || k === "k") { const i = ITEMS.findIndex(x => x.n === cur) + (k === "j" ? 1 : -1); if (ITEMS[i]) focus(ITEMS[i].n); }
});
document.getElementById("export").onclick = () => {
  const q = s => `"${String(s ?? "").replace(/"/g, '""')}"`;
  const rows = [["n", "section", "family", "question", "paper", "cited", "answer", "note"].join(",")].concat(ITEMS.map(i =>
    [i.n, i.section, i.family, i.question, i.paper, i.cited || "", (marks[i.n] || {}).a || "", (marks[i.n] || {}).note || ""].map(q).join(",")));
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.join("\n") + "\n"], {type: "text/csv"}));
  a.download = "gold_hand_check_results.csv"; a.click();
};
progress();
const first = ITEMS.find(i => !(marks[i.n] || {}).a);
if (first) focus(first.n, false);
</script></body></html>
"""


if __name__ == "__main__":
    evidence() if sys.argv[1:] == ["evidence"] else main()
