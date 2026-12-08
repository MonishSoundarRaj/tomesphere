"""Which released PDB links to keep, from out/pdb_link_audit.parquet (pdb_link_audit.py). The released links that the
context-checked full-text links (out/links_text.parquet) do not have are kept when the audit found PDB evidence:
  cue, table_cue, list    kept, except a mixed-case mention ("Fig. 1The", "6Map")
  none                    kept only when the paper cites some PDB entry with evidence, the id is not one of the
                          false-match patterns below, and the id is not blocked
  absent, mixed, table    dropped
False-match patterns (on the text around the mention): ends in an amino-acid code or a common word or unit (1HIS,
7THR, 1THE, 3FIG, 8YRS, 5MIN, 3DNA, 2XYT ...); powers of ten and receptor residue numbers (1x10, 2x57); chromosome bands
(1q21.1, 3q26.3); follows Fig. / Figure / Table; an antibody clone or reagent nearby (anti-, clone, antibody, agar).
Blocked ids: at least 20 released-only links across the corpus and under 10% of them with evidence (1THE, 9E10, 7H10 ...).

    ../sigir2027/bench/.venv/bin/python pdb_link_fix.py [sample]
Writes out/pdb_link_keep.parquet (id, target, keep, why); with "sample", prints random kept and dropped "none" links.
"""
import re
import sys

import duckdb

AA = "ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP TYR VAL"
WORDS = ("THE FIG AND MAP RAW TWO PER SEM HEX BOX XRD FAM AAD MER MOL BAR DNA RNA SEQ TOP MIN HRS YRS DAY XYT XTY "
         "WAY ONE TEN SIX NEW OLD ALL ARE CAN HAS NOT FOR USE KDA MAB SIR CLR TAB SUP DAT")
SUFFIX = set((AA + " " + WORDS).split())
EVIDENCE = ("cue", "table_cue", "list")


def false_pattern(t: str, snippet: str) -> str:
    if t[1:] in SUFFIX:
        return "word"
    if re.fullmatch(r"\d[X]\d\d", t):
        return "x-number"
    m = re.search(rf"(?<![A-Za-z0-9-]){re.escape(t)}(?![A-Za-z0-9-])", snippet, re.I)
    pre, post = (snippet[:m.start()], snippet[m.end():]) if m else (snippet, "")
    if re.fullmatch(r"\d[PQ]\d\d", t) and (re.match(r"\.\d", post) or re.search(r"chromosom", pre, re.I)):
        return "band"
    if re.search(r"(Fig\.?|Figure|FIG|Table|Data|Information)\s*$", pre):
        return "caption"
    if re.search(r"anti|clone|antibod|agar|Middlebrook", pre[-40:] + post[:40], re.I):
        return "reagent"
    return ""


def main():
    con = duckdb.connect()
    con.sql("create table a as select * from read_parquet('out/pdb_link_audit.parquet')")
    rows = con.execute("select id, target, label, \"case\", snippet from a").fetchall()
    stats = {}
    for pid, t, lab, case, _ in rows:
        n, ev = stats.get(t, (0, 0))
        stats[t] = (n + 1, ev + (lab in EVIDENCE))
    blocked = {t for t, (n, ev) in stats.items() if n >= 20 and ev < 0.1 * n}
    cited = {r[0] for r in con.execute("""select distinct id from read_parquet('out/links_text.parquet') where kind = 'pdb'
                                          union select distinct id from a where label in ('cue', 'table_cue', 'list')
                                          and "case" != 'mixed'""").fetchall()}
    out = []
    for pid, t, lab, case, snip in rows:
        if lab in EVIDENCE:
            keep, why = case != "mixed", lab if case != "mixed" else f"{lab}, mixed case"
        elif lab == "none":
            fp = false_pattern(t, snip or "")
            keep = pid in cited and not fp and t not in blocked
            why = fp or ("blocked id" if t in blocked else "paper cites PDB" if pid in cited else "paper cites no PDB")
        else:
            keep, why = False, lab
        out.append((pid, t, keep, why))
    con.execute("create table k(id varchar, target varchar, keep boolean, why varchar)")
    con.executemany("insert into k values (?, ?, ?, ?)", out)
    con.sql("copy k to 'out/pdb_link_keep.parquet' (format parquet)")
    print(f"{len(blocked)} blocked ids, e.g.", sorted(blocked, key=lambda t: -stats[t][0])[:25])
    print(con.sql("select keep, why, count(*) n from k group by all order by keep desc, n desc"))
    if "sample" in sys.argv:
        con.execute("select setseed(0.17)")
        for keep in (True, False):
            print(f"### none, keep={keep}")
            for t, why, snip in con.execute("""select k.target, k.why, a.snippet from k join a using (id, target)
                    where a.label = 'none' and k.keep = ? order by random() limit 25""", [keep]).fetchall():
                print(f"  {t} [{why}] | {(snip or '')[:170]}")


if __name__ == "__main__":
    main()
