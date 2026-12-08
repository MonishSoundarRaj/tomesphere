"""Release tables in dist/, from the built pieces in raw/ and out/:

  papers.parquet        one row per paper (8.59M): ids across sources (DOI, PMID, PMCID, arXiv, OpenAlex,
                        Semantic Scholar), title, authors, date, source URL, license and tier, OpenAlex fields. The
                        abstract is included where the license allows (open tier; all arXiv, which is CC0).
  abstracts_nc.parquet  id, license, abstract for the restricted tier (CC BY-NC / -ND), kept apart
  summaries.parquet     id, model, tldr, contribution, findings, paper_type (Qwen3-32B for biomedical
                        papers, GPT-4.1 nano for arXiv)
  entities_llm.parquet  the summary step's entities, with gene/protein links replaced by fix_genes.py
                        (organism column) and a `method` column
  entities_pubtator.parquet, links.parquet  copied

    ../sigir2027/bench/.venv/bin/python assemble.py dist
"""
import os
import sys

import duckdb

from licenses import from_pmc, from_rxiv, from_url, tier
from pgtext import pg_array

dist = sys.argv[1].rstrip("/")
os.makedirs(dist, exist_ok=True)
con = duckdb.connect()
con.sql("set preserve_insertion_order = false")
V = duckdb.sqltype("VARCHAR")
con.create_function("pg_text_array", pg_array, [V], duckdb.sqltype("VARCHAR[]"))
con.create_function("lic_pmc", lambda c: from_pmc(c, None), [V], V, null_handling="special")
con.create_function("lic_rxiv", from_rxiv, [V], V, null_handling="special")
con.create_function("lic_url", from_url, [V], V, null_handling="special")
con.create_function("tier", tier, [V], V, null_handling="special")
ZSTD = "(format parquet, compression zstd, row_group_size 100000)"

con.sql("""
create temp table pmc as
select id, any_value(pmid)::varchar pmid, lic_pmc(any_value(license_code)) license,
       bool_or(is_retracted) retracted
from read_json('raw/pmc/licenses.jsonl', format='newline_delimited',
               columns={id: 'varchar', status: 'varchar', pmid: 'bigint', license_code: 'varchar', is_retracted: 'boolean'})
where status = 'ok' group by id""")
# withdrawn from the PMC open-access subset at the publisher's request: metadata only
con.sql("create temp table withdrawn as select PMCID id from 'raw/pmc/removed_phe_articles_oa_subset.csv'")
con.sql("""
create temp table rxiv as
select lower(doi) doi, arg_max(license, try_cast(version as int)) license,
       arg_min(date, try_cast(version as int)) first_date,
       nullif(arg_max(published, try_cast(version as int)), 'NA') published_doi
from read_json('raw/rxiv/licenses.jsonl', format='newline_delimited',
               columns={doi: 'varchar', version: 'varchar', license: 'varchar', date: 'varchar', published: 'varchar'})
where doi is not null group by 1""")

# eLife and F1000Research articles are also deposited in PMC: link each to its PMC record (F1000 DOIs carry
# a version suffix that the PMC copy may not share)
con.sql(r"""
create temp table twin as
with d as (
  select id, source, lower(doi) doi, regexp_replace(lower(doi), '^(10\.12688/f1000research\.\d+)\.\d+$', '\1') base
  from 'raw/bio_papers_load.parquet' where source in ('pmc', 'elife', 'f1000'))
select id, arg_max(pmc_id, pmc_doi) pmc_id from (
  select e.id, m.id pmc_id, m.doi pmc_doi from d e join d m on m.doi = e.doi where e.source in ('elife', 'f1000') and m.source = 'pmc'
  union all
  select e.id, m.id, m.doi from d e join d m on m.base = e.base where e.source = 'f1000' and m.source = 'pmc'
) group by id""")

con.sql(f"""
create temp table bio as
select p.id, p.source, p.title, p.abstract,
       pg_text_array(p.authors) authors,
       coalesce(r.first_date, p.date) date,
       p.doi, pmc.pmid, case when p.source = 'pmc' then p.id else tw.pmc_id end pmcid, null::varchar arxiv_id,
       nullif(p.s2_corpusid, '') s2_corpusid, r.published_doi, null::varchar[] categories,
       case when w.id is not null then null
            when p.source = 'pmc' then pmc.license
            when p.source in ('biorxiv', 'medrxiv') then lic_rxiv(r.license)
            else 'CC-BY' end license,
       coalesce(pmc.retracted, false) retracted_nlm
from 'raw/bio_papers_load.parquet' p
left join pmc on pmc.id = p.id
left join rxiv r on p.source in ('biorxiv', 'medrxiv') and r.doi = lower(p.id)
left join withdrawn w on w.id = p.id
left join twin tw on tw.id = p.id""")

con.sql("""
create temp table ax as
select id, 'arxiv' source, regexp_replace(title, '\\s*\\n\\s*', ' ', 'g') title,
       trim(regexp_replace(abstract, '\\s*\\n\\s*', ' ', 'g')) abstract,
       [trim(concat_ws(' ', a[2], a[1], nullif(a[3], ''))) for a in authors_parsed] authors,
       first_version_date::varchar date, doi, null::varchar pmid, null::varchar pmcid, id arxiv_id,
       null::varchar s2_corpusid, null::varchar published_doi, string_split(categories, ' ') categories,
       coalesce(lic_url(license_url), 'ARXIV-NONEXCLUSIVE') license, false retracted_nlm
from 'raw/arxiv_papers.parquet'""")

con.sql(f"""
copy (
  select u.id, u.source, u.title,
         case when u.source = 'arxiv' or tier(u.license) = 'open' then u.abstract end abstract,
         u.authors, u.date, u.doi, u.pmid, u.pmcid, u.arxiv_id, o.openalex_id, u.s2_corpusid,
         u.published_doi, u.categories, u.license, tier(u.license) license_tier,
         o.citation_count, coalesce(o.is_retracted, false) or u.retracted_nlm is_retracted,
         coalesce(o.primary_topic->>'name', o.primary_topic->>'display_name') topic, o.primary_topic->>'field' field,
         case when u.source = 'arxiv' then 'https://arxiv.org/abs/' || u.id
              when u.source = 'pmc' then 'https://pmc.ncbi.nlm.nih.gov/articles/' || u.id || '/'
              else 'https://doi.org/' || u.doi end url
  from (select * from bio union all select * from ax) u
  -- the live database stores '' for the 1.27M arXiv papers that OpenAlex did not match
  left join (select * from 'out/openalex.parquet' where openalex_id <> '') o using (id)
) to '{dist}/papers.parquet' {ZSTD}""")

con.sql(f"""
copy (select id, source, license, abstract from bio where tier(license) = 'restricted' and abstract is not null)
to '{dist}/abstracts_nc.parquet' {ZSTD}""")

# paper_type is free text from the model; the long tail (types under 1,000 papers) becomes 'other'
con.sql(f"""
copy (
  with s as (
    select id, 'Qwen3-32B' model, tldr, contribution, findings, nullif(nullif(paper_type, ''), 'None') paper_type from 'out/summaries.parquet'
    union all
    select id, 'GPT-4.1-nano' model, tldr, contribution, findings, nullif(nullif(paper_type, ''), 'None') from 'out/summaries_arxiv.parquet'
  )
  select id, model, tldr, contribution, findings,
         case when count(*) over (partition by paper_type) < 1000 and paper_type is not null then 'other' else paper_type end paper_type
  from s
) to '{dist}/summaries.parquet' {ZSTD}""")

con.sql(f"""
copy (
  select id, type, mention, concept_id, mesh_id, null::varchar organism, 'exact' method
  from 'out/entities_llm.parquet' where type not in ('gene', 'protein')
  union all
  select id, type, mention, concept_id, null mesh_id, organism, 'organism_' || how method
  from 'out/genes_fixed.parquet'
) to '{dist}/entities_llm.parquet' {ZSTD}""")

for t in ("entities_pubtator", "links"):
    con.sql(f"copy (select * from 'out/{t}.parquet') to '{dist}/{t}.parquet' {ZSTD}")

for t in ("papers", "abstracts_nc", "summaries", "entities_llm", "entities_pubtator", "links"):
    print(t, con.sql(f"select count(*) from '{dist}/{t}.parquet'").fetchall()[0][0], flush=True)
print(con.sql(f"""select source, license_tier, count(*), count(abstract), count(doi), count(pmid), count(openalex_id)
                  from '{dist}/papers.parquet' group by all order by 1, 2""").fetchall())
