"""Corrected links table: out/links_v3/data_0.parquet, same columns as dist/links (id, kind, target).

  clinicaltrials  the released links plus the trial ids found in the full text (out/links_text.parquet, text_links.py),
                  which the released table missed (ids in tables and Markdown links; bioRxiv / medRxiv)
  pdb             the full-text links (an id within 100 characters of PDB / Protein Data Bank / RCSB / wwPDB, or linked
                  to itself, and in the PDB's id list), without ids whose letters are a word (1THE, 3FIG, 5MAP, 3DNA:
                  "Figure 1The ..." next to "PDB"), plus the released links that pdb_link_audit.py / pdb_link_fix.py
                  found PDB evidence for (a cue within 150 characters, a table that names PDB, a list of PDB ids).
                  The other released PDB links are dropped: "Fig. 1The", 6His, antibody clones, 2xYT medium, CYP2C19 ...
                  (hand-checked samples: logs/pdb_link_fix.txt)
  cod, zenodo     unchanged (COD links come from COD's records of each structure's paper; Zenodo DOIs are unambiguous)

    ../sigir2027/bench/.venv/bin/python build_links_v3.py | tee logs/build_links_v3.txt
Swapped into dist/links on 2026-11-26. The released table it corrects, and its sample, are kept in out/links_v1_released/.
"""
import os

import duckdb

from pdb_link_fix import WORDS

HERE = os.path.dirname(os.path.abspath(__file__))
V1 = f"{HERE}/out/links_v1_released/data_0.parquet"  # the released table (dist/links until 2026-11-26)


def main():
    os.makedirs(f"{HERE}/out/links_v3", exist_ok=True)
    words = ", ".join(f"'{w}'" for w in WORDS.split())
    con = duckdb.connect()
    con.sql(f"""create table v3 as
        select id, kind, target from read_parquet('{V1}') where kind in ('cod', 'zenodo')
        union select id, kind, upper(target) from read_parquet('{V1}') where kind = 'clinicaltrials'
        union select id, kind, upper(target) from read_parquet('{HERE}/out/links_text.parquet') where kind = 'clinicaltrials'
        union select id, kind, upper(target) from read_parquet('{HERE}/out/links_text.parquet')
              where kind = 'pdb' and substr(upper(target), 2) not in ({words})
        union select id, 'pdb', target from read_parquet('{HERE}/out/pdb_link_keep.parquet')
              where keep and why in ('cue', 'table_cue', 'list')""")
    con.sql(f"copy (select * from v3 order by id, kind, target) to '{HERE}/out/links_v3/data_0.parquet' (format parquet)")
    old = dict(con.execute(f"select kind, count(*) from read_parquet('{V1}') group by kind").fetchall())
    new = dict(con.execute("select kind, count(*) from v3 group by kind").fetchall())
    papers = dict(con.execute("select kind, count(distinct id) from v3 group by kind").fetchall())
    for k in sorted(new):
        print(f"{k:15} released {old.get(k, 0):9,} -> v3 {new[k]:9,} links ({papers[k]:,} papers)")
    print(f"{'total':15} released {sum(old.values()):9,} -> v3 {sum(new.values()):9,}")


if __name__ == "__main__":
    main()
