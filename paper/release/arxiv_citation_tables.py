"""arXiv layers from the live-database copy (raw/arxiv_openalex.jsonl) plus the citation graph:

  summaries_arxiv.parquet  id, tldr, contribution, findings, paper_type (GPT-4.1 nano via Azure OpenAI,
                           from title + abstract; OpenAI's terms apply to this table)
  openalex.parquet         id, openalex_id, citation_count, is_retracted, primary_topic, topics, keywords
                           for every paper with an OpenAlex match (OpenAlex is CC0)
  citations.parquet        citing, cited (OpenAlex work ids "W...") with our paper id on each side when the
                           work is in the snapshot. Edges: every OpenAlex work citing a biomedical paper
                           (R2 backup citation_edges2, 2026-09-01) and the OpenAlex reference list of
                           each arXiv paper (live database, 2026-11-20).

    ../sigir2027/bench/.venv/bin/python arxiv_citation_tables.py out/
"""
import sys

import duckdb

out = sys.argv[1].rstrip("/")
con = duckdb.connect()
con.sql("set preserve_insertion_order = false")
con.sql("""
create table ax as select * from read_json('raw/arxiv_openalex.jsonl', format='newline_delimited',
  columns={id: 'varchar', openalex_id: 'varchar', citation_count: 'int', is_retracted: 'boolean',
           primary_topic: 'json', topics: 'json', keywords: 'json', tldr: 'varchar', contribution: 'varchar',
           findings: 'varchar[]', paper_type: 'varchar', referenced_works: 'varchar[]'})
where id is not null""")

con.sql(f"""copy (select id, tldr, contribution, findings, paper_type from ax where tldr is not null)
to '{out}/summaries_arxiv.parquet' (format parquet, compression zstd)""")

con.sql(f"""copy (
  select id, openalex_id, citation_count, is_retracted, primary_topic, topics, keywords from ax where openalex_id is not null
  union all
  select id, openalex_id, try_cast(citation_count as int), try_cast(is_retracted as boolean),
         json(primary_topic), json(topics), json(keywords)
  from 'raw/bio_papers_load.parquet' where openalex_id is not null
) to '{out}/openalex.parquet' (format parquet, compression zstd)""")

con.sql(f"create table oa as select id, openalex_id from '{out}/openalex.parquet'")
con.sql(f"""copy (
  with e as (
    select 'W' || citing_id as citing, 'W' || cited_id as cited from 'raw/citation_edges2.parquet'
    union
    select ax.openalex_id, regexp_replace(unnest(referenced_works), '^https?://openalex.org/', '')
    from ax where referenced_works is not null and openalex_id is not null)
  select e.citing, e.cited, a.id as citing_id, b.id as cited_id
  from e left join oa a on a.openalex_id = e.citing left join oa b on b.openalex_id = e.cited
) to '{out}/citations.parquet' (format parquet, compression zstd)""")

for name in ("summaries_arxiv", "openalex", "citations"):
    print(name, con.sql(f"select count(*) from '{out}/{name}.parquet'").fetchall()[0][0])
print("citation edges with both ends in the snapshot:",
      con.sql(f"select count(*) from '{out}/citations.parquet' where citing_id is not null and cited_id is not null").fetchall()[0][0])
print("by citing source:", con.sql(f"""
  select case when citing_id is null then 'outside' when citing_id like 'PMC%' or citing_id like '10.%' then 'biomedical' else 'arxiv' end s,
         case when cited_id is null then 'outside' when cited_id like 'PMC%' or cited_id like '10.%' then 'biomedical' else 'arxiv' end t,
         count(*) from '{out}/citations.parquet' group by all order by 3 desc""").fetchall())
