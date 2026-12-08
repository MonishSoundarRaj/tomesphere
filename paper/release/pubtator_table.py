"""Curated entity links from PubTator3 (NCBI, public domain; per-type files of 2026-11-17, keyed by
PMID) for the snapshot's papers. PMC papers get their PMID from NLM's PMC metadata
(raw/pmc/licenses.jsonl). At most CAP concepts per paper and type, text-mined PubTator3 rows first,
because curated tables also link reference papers to thousands of genes (one Gene Ontology paper has
24.5M gene2pubmed rows).

    ../sigir2027/bench/.venv/bin/python pubtator_table.py out/entities_pubtator.parquet
"""
import sys

import duckdb

CAP = 50
TYPES = {"gene": "gene", "disease": "disease", "chemical": "chemical", "species": "species",
         "cellline": "cell_line", "mutation": "variant"}

con = duckdb.connect()
con.sql("set preserve_insertion_order = false")
con.sql("""
create table pmid_map as
select id, any_value(try_cast(pmid as bigint)) as pmid
from read_json('raw/pmc/licenses.jsonl', format='newline_delimited',
               columns={id: 'varchar', status: 'varchar', pmid: 'varchar'})
where status = 'ok' and try_cast(pmid as bigint) is not null
group by id
""")
print("PMC papers with a PMID:", con.sql("select count(*) from pmid_map").fetchall()[0][0])
parts = []
for f, t in TYPES.items():
    parts.append(f"""
      select m.id, '{t}' as type, p.concept_id, string_split(p.mentions, '|') as mentions, p.resource
      from read_csv('raw/pubtator3/{f}2pubtator3.gz', delim='\t', header=false, quote='',
                    columns={{'pmid': 'BIGINT', 'ptype': 'VARCHAR', 'concept_id': 'VARCHAR', 'mentions': 'VARCHAR', 'resource': 'VARCHAR'}},
                    ignore_errors=true)
           p join pmid_map m on m.pmid = p.pmid
      where p.concept_id is not null and p.concept_id <> '-'""")
con.sql(f"""
copy (
  select id, type, concept_id, mentions, resource from (
    select *, row_number() over (partition by id, type
                                 order by (resource like '%PubTator3%') desc, len(mentions) desc, concept_id) as k
    from ({' union all '.join(parts)})
  ) where k <= {CAP}
  order by id, type
) to '{sys.argv[1]}' (format parquet, compression zstd)
""")
print(con.sql(f"select type, count(distinct id) papers, count(*) links from '{sys.argv[1]}' group by 1 order by 2 desc").fetchall())
