"""Audit of the released PDB links (dist/links until 2026-11-26, now out/links_v1_released; kind pdb) that the
context-checked full-text links (out/links_text.parquet, text_links.py) do not have. The released table took PDB ids
from the live database's column, filled without a context check, so it holds strings shaped like PDB ids: "Fig. 1The
...", "6His", antibody clones (9E10, 2G12), Middlebrook 7H10, 2xYT medium, CYP2C19, 7-AAD (found 2026-11-24 in the
benchmark's gold, sigir2027/bench/tomebench/gold_v3.py).

For each such (paper, id), from the paper's full text (or title + abstract when there is none), the first that holds:
  absent     no standalone mention (no letter, digit or hyphen next to it): "CYP2C19", "145-2C11"
  cue        a standalone mention with PDB, Protein Data Bank, RCSB, wwPDB, accession or an rcsb.org / PDBe link within
             150 characters
  mixed      every standalone mention is in mixed case: "Fig. 1The", "6His", "Fig. 4HuR"
  table_cue  a table cell holding just the id, in a table whose caption or header names PDB (or another cue)
  list       next to another PDB-shaped id the paper is linked to, in a paper that cites some PDB entry with a cue
             ("1Z98, 3CN5, 4JC6"); not for ids like 1x43 / 3X10 (receptor residue numbers, powers of ten)
  table      a table cell holding just the id, with no cue in the table
  none       a standalone mention with none of these

    ../sigir2027/bench/.venv/bin/python -u pdb_link_audit.py | tee logs/pdb_link_audit.txt
Writes out/pdb_link_audit.parquet (id, target, label, case, snippet). Goes file by file (DuckDB over all full text in
one query spilled 146 GB before).
"""
import glob
import os
import re
from collections import Counter

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DIST, OUT = os.path.join(HERE, "dist"), os.path.join(HERE, "out")
CUE = re.compile(r"\bPDB|Protein Data Bank|RCSB|wwPDB|accession|rcsb\.org|ebi\.ac\.uk/pdbe", re.I)
ID = r"[1-9][A-Za-z0-9]{3}"


def mentions(text: str, t: str):
    return list(re.finditer(rf"(?<![A-Za-z0-9-]){re.escape(t)}(?![A-Za-z0-9-])", text, re.I))


def label(text: str, t: str, cued: set, linked: set) -> tuple[str, str, str]:
    """cued: the paper's PDB ids with a cue (full-text links and cue mentions); linked: all its PDB ids."""
    ms = mentions(text, t)
    if not ms:
        return "absent", "", ""
    s = ms[0].group(0)
    case = "upper" if s == s.upper() else "lower" if s == s.lower() else "mixed"
    snip = lambda m: re.sub(r"\s+", " ", text[max(0, m.start() - 80): m.end() + 60])
    for m in ms:
        if CUE.search(text[max(0, m.start() - 150): m.end() + 150]):
            return "cue", case, snip(m)
    ms = [m for m in ms if m.group(0) in (m.group(0).upper(), m.group(0).lower())]
    if not ms:
        return "mixed", case, ""
    cells = [m for m in ms if re.search(rf"(<t[dh][^>]*>|\|)\s*{re.escape(t)}\s*(</t[dh]>|\|)",
                                        text[max(0, m.start() - 60): m.end() + 10], re.I)]
    for m in cells:
        start = max(text.rfind("<table", max(0, m.start() - 30000), m.start()), text.rfind("\n\n", 0, m.start()))
        if CUE.search(text[max(0, start - 1500): m.start()]):
            return "table_cue", case, snip(m)
    if cued and not re.fullmatch(r"\d[xX]\d\d", t):
        for m in ms:
            left = re.sub(r"<[^>]+>", " ", text[max(0, m.start() - 200): m.start()])
            right = re.sub(r"<[^>]+>", " ", text[m.end(): m.end() + 200])
            near = re.findall(rf"(?<![A-Za-z0-9-])({ID})(?:[\s,;()]|and)*$", left) + \
                re.findall(rf"^(?:[\s,;()]|and)*({ID})(?![A-Za-z0-9-])", right)
            if any(o.upper() != t and o.upper() in linked for o in near):
                return "list", case, snip(m)
    if cells:
        return "table", case, snip(cells[0])
    return "none", case, snip(ms[0])


def main():
    con = duckdb.connect()
    con.sql("set memory_limit = '8GB'")
    con.sql(f"""create table todo as
        select distinct id, upper(target) as target from read_parquet('{OUT}/links_v1_released/data_0.parquet') where kind = 'pdb'
        except select distinct id, upper(target) from read_parquet('{OUT}/links_text.parquet') where kind = 'pdb'""")
    con.sql(f"""create table cued as select distinct id, upper(target) as target from read_parquet('{OUT}/links_text.parquet')
                where kind = 'pdb'""")
    todo, cued = {}, {}
    for pid, t in con.execute("select id, target from todo").fetchall():
        todo.setdefault(pid, []).append(t)
    for pid, t in con.execute("select id, target from cued").fetchall():
        cued.setdefault(pid, set()).add(t)

    def audit(pid: str, text: str):
        text = text or ""
        cue = {t for t in todo[pid] if any(CUE.search(text[max(0, m.start() - 150): m.end() + 150]) for m in mentions(text, t))}
        c = cued.get(pid, set()) | cue
        linked = c | set(todo[pid])
        return [(pid, t, *label(text, t, c, linked)) for t in todo[pid]]
    print("released PDB links without a full-text context link:", sum(map(len, todo.values())), flush=True)
    con.sql("create table want as select distinct id from todo")
    rows, seen = [], set()
    files = sorted(glob.glob(f"{DIST}/fulltext/*.parquet"))
    for i, f in enumerate(files, 1):
        got = con.execute(f"""select id, concat_ws(' ', title, abstract, body_md, tables::varchar, figures::varchar)
                              from read_parquet('{f}') join want using (id)""").fetchall()
        for pid, text in got:
            seen.add(pid)
            rows += audit(pid, text)
        if i % 50 == 0:
            print(f"  {i}/{len(files)} files, {len(rows)} links", flush=True)
    rest = con.execute(f"""select id, concat_ws(' ', title, abstract) from read_parquet('{DIST}/papers/*.parquet')
                           join want using (id)""").fetchall()
    for pid, text in rest:
        if pid not in seen:
            rows += audit(pid, text)
    con.execute("create table audit(id varchar, target varchar, label varchar, \"case\" varchar, snippet varchar)")
    con.executemany("insert into audit values (?, ?, ?, ?, ?)", rows)
    con.sql(f"copy audit to '{OUT}/pdb_link_audit.parquet' (format parquet)")
    print(f"\n{len(rows)} links audited:", dict(Counter(r[2] for r in rows)))
    print("by label and case:", sorted(Counter((r[2], r[3]) for r in rows).items(), key=lambda x: -x[1]))


if __name__ == "__main__":
    main()
