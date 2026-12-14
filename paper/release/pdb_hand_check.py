"""Hand check of PDB links (2026-12-13): a page for the author to mark, by reading the text around each mention,
whether a paper cites the PDB entry. Replaces the samples Claude read (main.tex, Sections 3 and 4).

  A  88 released PDB links: 30 kept for a cue within 150 characters (pdb_link_fix.py why = cue) and 58 kept for other
     evidence (a table that names PDB, a list of PDB ids), drawn with a fixed seed from the links in dist/links
  B  every PDB registry gold paper (v2) without a cue near the mention (tomebench/pdb_gold_audit.py: loose or none),
     which gold_v3.py decided by reading; Claude's decisions go to the items file only, not the page

    ../sigir2027/bench/.venv/bin/python pdb_hand_check.py
Writes logs/pdb_hand_check_items.jsonl and logs/pdb_hand_check.html (open it; Export saves the marks as a CSV).
"""
import glob
import json
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import duckdb
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
DIST, OUT = f"{HERE}/dist", f"{HERE}/out"
TB = os.path.abspath(f"{HERE}/../sigir2027/bench/data/tomebench")
sys.path.insert(0, os.path.abspath(f"{HERE}/../sigir2027/bench/tomebench"))
from gold_v3 import CITES  # noqa: E402



def clean(s: str) -> str:
    s = re.sub(r"</?(tr|thead|tbody)[^>]*>", "\n", s)
    s = re.sub(r"</?t[dh][^>]*>", " | ", s)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", s)).strip()


def mentions(text: str, code: str):
    """Standalone mentions of the code; failing those, any occurrence (\"145-2C11\", \"1and\" inside a word)"""
    alone = [m.start() for m in re.finditer(rf"(?<![A-Za-z0-9-]){re.escape(code)}(?![A-Za-z0-9-])", text, re.I)]
    return alone or [m.start() for m in re.finditer(re.escape(code), text, re.I)]


def context(text: str, pos: int, width: int = 450) -> dict:
    ctx = {"text": clean(text[max(0, pos - width): pos + width])}
    t = text.rfind("<table", 0, pos)
    if t >= 0 and text.find("</table>", t, pos) < 0:  # inside a table: show its header row
        ctx["header"] = clean(text[t: text.find("</tr>", t) + 5])[:300]
    return ctx


def rcsb_title(code: str) -> str:
    try:
        r = requests.get(f"https://data.rcsb.org/rest/v1/core/entry/{code}", timeout=20)
        return r.json().get("struct", {}).get("title", "") if r.ok else "(not a PDB entry)" if r.status_code == 404 else ""
    except Exception:
        return ""


def paper_url(pid: str) -> str:
    return f"https://pmc.ncbi.nlm.nih.gov/articles/{pid}/" if pid.startswith("PMC") else f"https://doi.org/{pid}"


def main():
    con = duckdb.connect()
    kept = con.execute(f"""select k.id, k.target, k.why, a.snippet from '{OUT}/pdb_link_keep.parquet' k
        join '{OUT}/pdb_link_audit.parquet' a using (id, target)
        join (select id, target from '{DIST}/links/*.parquet' where kind = 'pdb') l using (id, target)
        where k.keep and k.why in ('cue', 'table_cue', 'list') order by 1, 2""").fetchall()
    rng = random.Random(2026)
    cue = rng.sample([r for r in kept if r[2] == "cue"], 30)
    other = rng.sample([r for r in kept if r[2] != "cue"], 58)
    items = [{"section": "A", "kind": "cue nearby" if r[2] == "cue" else "other evidence", "why": r[2], "paper": r[0],
              "code": r[1], "snippet": r[3]} for r in cue + other]

    qs = {q["id"]: q for q in map(json.loads, open(f"{TB}/registry.jsonl")) if q["kind"] == "pdb"}
    audit = json.load(open(f"{TB}/pdb_gold_audit.json"))
    for qid, papers in sorted(audit.items()):
        for pid, lab in sorted(papers.items()):
            if lab in ("loose", "none"):
                items.append({"section": "B", "kind": f"gold, {lab}", "paper": pid, "code": qs[qid]["record_id"],
                              "question": qid, "record": qs[qid].get("registry_title", ""),
                              "claude_kept": (qid, pid) in CITES})

    con.execute("create table want(id varchar)")
    con.executemany("insert into want values (?)", [(p,) for p in sorted({i["paper"] for i in items})])
    files = [f for t in ("fulltext", "fulltext_nc", "fulltext_arxiv") for f in sorted(glob.glob(f"{DIST}/{t}/*.parquet"))]
    text = dict(con.execute(f"""select f.id, concat_ws(' ', f.title, f.abstract, f.body_md, f.tables::varchar, f.figures::varchar)
                                from read_parquet({files!r}, union_by_name = true) f join want using (id)""").fetchall())
    for it in items:
        t = text.get(it["paper"], "")
        pos = mentions(t, it["code"])
        if it["section"] == "A" and it["snippet"]:  # the mention the audit labelled
            at = t.find(it["snippet"][:60])
            pos = sorted(pos, key=lambda p: abs(p - at - 75)) if at >= 0 else pos
        it["contexts"] = [context(t, p) for p in pos[:3]] or [{"text": "(no mention found in the released text)"}]
        it["mentions"] = len(pos)
    codes = sorted({i["code"] for i in items})
    with ThreadPoolExecutor(8) as ex:
        titles = dict(zip(codes, ex.map(rcsb_title, codes)))
    for n, it in enumerate(items, 1):
        it["n"], it["title"], it["url"] = n, titles[it["code"]], paper_url(it["paper"])

    os.makedirs(f"{HERE}/logs", exist_ok=True)
    with open(f"{HERE}/logs/pdb_hand_check_items.jsonl", "w") as f:
        for it in items:
            f.write(json.dumps(it) + "\n")
    page = [{k: v for k, v in it.items() if k not in ("claude_kept", "snippet", "why")} for it in items]
    tpl = open(f"{HERE}/pdb_hand_check.tpl.html").read()
    open(f"{HERE}/logs/pdb_hand_check.html", "w").write(tpl.replace("/*ITEMS*/[]", json.dumps(page).replace("</", "<\\/")))
    print(f"{len(items)} items: A {sum(i['section'] == 'A' for i in items)}, B {sum(i['section'] == 'B' for i in items)}; "
          f"no mention found: {sum(1 for i in items if not i['mentions'])}; no RCSB title: {sum(1 for c in codes if not titles[c])}")


if __name__ == "__main__":
    main()
