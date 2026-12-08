"""Trial and PDB links found by pattern in the released full texts, kept only if the registry lists the id
(raw/registry_ids from fetch_registry_ids.py). The released links.parquet took these from the live database's
nct_ids / pdb_ids columns, which miss ids in tables and Markdown links, and have none for bioRxiv / medRxiv.

  ClinicalTrials.gov  NCT + 8 digits anywhere in the title, abstract, body, tables or figure legends
  PDB                 a 4-character id (digit 1-9 + 3 letters or digits) within 100 characters of "PDB",
                      "Protein Data Bank", "RCSB" or "wwPDB", or written as a link to itself ([1BNA](1BNA))

    ../sigir2027/bench/.venv/bin/python -u text_links.py dist out/links_text.parquet
Writes the text links (id, kind, target) and prints how they compare with the released links (dist/links until
2026-11-26, now out/links_v1_released).
"""
import glob
import os
import sys

import duckdb

dist, out = sys.argv[1].rstrip("/"), sys.argv[2]
V1 = os.path.join(os.path.dirname(os.path.abspath(dist)), "out", "links_v1_released", "data_0.parquet")
con = duckdb.connect()
con.sql("set threads = 6")
con.sql("set memory_limit = '16GB'")
con.sql("set preserve_insertion_order = false")
con.sql("set max_temp_directory_size = '20GiB'")  # never fill the disk
con.sql("create table nct as select upper(column0) as target from read_csv('raw/registry_ids/nct_ids.txt', header=false)")
con.sql("create table pdb as select upper(column0) as target from read_csv('raw/registry_ids/pdb_ids.txt', header=false)")
TEXT = "upper(concat_ws(' ', title, abstract, body_md, tables::varchar, figures::varchar))"
PDB_TOKEN = r"(?:^|[^A-Z0-9])([1-9][A-Z0-9]{3})(?:[^A-Z0-9]|$)"
con.sql("create table raw(id varchar, ncts varchar[], pdbs varchar[])")
files = sorted(glob.glob(f"{dist}/fulltext/*.parquet")) + sorted(glob.glob(f"{dist}/fulltext_arxiv/*.parquet"))
for f in files[:int(sys.argv[3])] if len(sys.argv) > 3 else files:  # optional third argument: first N files (a test)
    # one file at a time and one pass over each row's text, so no text is held or spilled
    con.sql(f"""
    insert into raw
    select * from (select id, list_distinct(regexp_extract_all(txt, 'NCT\\d{{8}}')) as ncts,
           list_distinct(list_concat(
             flatten(list_transform(regexp_extract_all(txt, '[^\\n]{{0,100}}(?:PDB|PROTEIN DATA BANK|RCSB)[^\\n]{{0,100}}'),
                                    lambda w: regexp_extract_all(w, '{PDB_TOKEN}', 1))),
             list_transform(list_filter(regexp_extract_all(txt, '\\[[1-9][A-Z0-9]{{3}}\\]\\([1-9][A-Z0-9]{{3}}\\)'),
                                        lambda m: substr(m, 2, 4) = substr(m, 8, 4)), lambda m: substr(m, 2, 4)))) as pdbs
    from (select id, {TEXT} as txt from read_parquet('{f}'))) where len(ncts) > 0 or len(pdbs) > 0""")
    print(f.split("/")[-2], f.split("/")[-1], con.sql("select count(*) from raw").fetchall()[0][0], flush=True)
con.sql("""
create table found as
select distinct id, 'clinicaltrials' as kind, unnest(ncts) as target from raw
union
select distinct id, 'pdb', unnest(pdbs) from raw""")
con.sql("delete from found where (kind = 'clinicaltrials' and target not in (select target from nct)) "
        "or (kind = 'pdb' and target not in (select target from pdb))")
con.sql(f"copy (select * from found order by kind, id, target) to '{out}' (format parquet, compression zstd)")
con.sql(f"create view old as select id, kind, upper(target) as target from read_parquet('{V1}') "
        "where kind in ('clinicaltrials', 'pdb')")
con.sql(f"create view src as select id, source from read_parquet('{dist}/papers/*.parquet')")
con.sql("create table oldk as select distinct id, kind from old")
print("kind, source: old links, text links, both, text only, old only, papers gaining a first link")
for r in con.sql("""
  with j as (select id, kind, a.target is not null as in_old, b.target is not null as in_text
             from old a full join found b using (id, kind, target))
  select j.kind, src.source, count(*) filter (where in_old), count(*) filter (where in_text),
         count(*) filter (where in_old and in_text), count(*) filter (where in_text and not in_old),
         count(*) filter (where in_old and not in_text), count(distinct j.id) filter (where in_text and k.id is null)
  from j join src using (id) left join oldk k on k.id = j.id and k.kind = j.kind
  group by all order by 1, 3 desc""").fetchall():
    print("  ", r)
