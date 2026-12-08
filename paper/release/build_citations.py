"""Citation tables for the release, from OpenAlex edges (out/citations.parquet) and the papers' own parsed
reference lists: arXiv ids and DOIs from every arXiv record (out/arxiv_refs), and DOIs and PubMed IDs
from the biomedical full text (out/fulltext*, part-*.parquet). A reference resolves to a snapshot paper by
arXiv id, DOI (arXiv's 10.48550/arXiv.* DOIs included) or PMID.

  dist/citations/           citing_id, cited_id, from_openalex, from_references: both ends in the snapshot
  dist/citations_external/  citing_id, citing_openalex, cited_id, cited_openalex, cited_doi: edges with
                            one end outside the snapshot (OpenAlex works, or a DOI in a reference list)

    ../sigir2027/bench/.venv/bin/python build_citations.py dist [out_dir]
"""
import glob
import os
import sys

import duckdb

dist = sys.argv[1].rstrip("/")
OUT = sys.argv[2] if len(sys.argv) > 2 else dist  # e.g. a scratch folder for a trial run
for d in ("citations", "citations_external"):
    os.makedirs(f"{OUT}/{d}", exist_ok=True)
P = f"{dist}/papers.parquet" if os.path.exists(f"{dist}/papers.parquet") else f"{dist}/papers/*.parquet"
# working tables live in a compressed database file, not RAM (out/citations_build.duckdb, ~10 GB)
con = duckdb.connect("out/citations_build.duckdb")
con.sql("set preserve_insertion_order = false")
# capped so the run cannot starve the Mac of memory or fill the disk; it errors out instead
con.sql("set memory_limit = '16GB'")
con.sql("set max_temp_directory_size = '80GB'")
ZSTD = "(format parquet, compression zstd, row_group_size 1000000, file_size_bytes '1GB', overwrite true)"

con.sql(f"""
create or replace table by_key as
select 'ax:' || arxiv_id k, id from '{P}' where arxiv_id is not null
union all select 'doi:' || lower(doi), id from '{P}' where doi is not null
union all select 'doi:10.48550/arxiv.' || lower(arxiv_id), id from '{P}' where arxiv_id is not null
union all select 'pmid:' || pmid, id from '{P}' where pmid is not null""")
# a key that names two papers (a DOI shared by two records) resolves to neither
con.sql("create or replace table keymap as select k, any_value(id) id from by_key group by k having count(distinct id) = 1")

con.sql("""
create or replace table refs as
select id citing_id, 'ax:' || unnest(arxiv_ids) k from 'out/arxiv_refs/part-*.parquet' where n >= 0
union all
select id, 'doi:' || unnest(dois) from 'out/arxiv_refs/part-*.parquet' where n >= 0""")
bio = sorted(f for pat in ("out/fulltext/*/part-0*.parquet", "out/fulltext/*/part-nlm-*.parquet", "out/fulltext_rx/*/part-*.parquet")
             for f in glob.glob(pat))
# one streaming pass over the DOI and PMID of each reference; the citation text is never unnested
con.sql(f"""
insert into refs
select id, case when doi is not null and doi <> '' then 'doi:' || regexp_replace(lower(trim(doi)), '^https?://(dx\\.)?doi\\.org/', '')
                else 'pmid:' || trim(pmid) end
from (select id, unnest(list_transform("references", lambda x: x.doi)) doi, unnest(list_transform("references", lambda x: x.pmid)) pmid
      from read_parquet({bio}))
where (doi is not null and doi <> '') or (pmid is not null and pmid <> '' and doi is null)""")

con.sql("""
create or replace table ref_edges as
select distinct r.citing_id, m.id cited_id, case when m.id is null and r.k like 'doi:%' then substr(r.k, 5) end cited_doi
from refs r left join keymap m using (k)
where m.id is null or m.id <> r.citing_id""")

con.sql(f"""
copy (
  with oa as (select distinct citing_id, cited_id from 'out/citations.parquet' where citing_id is not null and cited_id is not null and citing_id <> cited_id),
       rf as (select distinct citing_id, cited_id from ref_edges where cited_id is not null)
  select coalesce(oa.citing_id, rf.citing_id) citing_id, coalesce(oa.cited_id, rf.cited_id) cited_id,
         oa.citing_id is not null from_openalex, rf.citing_id is not null from_references
  from oa full join rf on oa.citing_id = rf.citing_id and oa.cited_id = rf.cited_id
) to '{OUT}/citations' {ZSTD}""")

con.sql(f"""
copy (
  select citing_id, citing citing_openalex, cited_id, cited cited_openalex, null::varchar cited_doi
  from 'out/citations.parquet' where citing_id is null or cited_id is null
  union all
  select citing_id, null, null, null, cited_doi from ref_edges where cited_id is null and cited_doi is not null
) to '{OUT}/citations_external' {ZSTD}""")

print(con.sql(f"""select from_openalex, from_references, count(*) from '{OUT}/citations/*.parquet' group by all order by all""").fetchall())
print(con.sql(f"""
  select case when citing_id like 'PMC%' or citing_id like '10.%' then 'bio' else 'arxiv' end s,
         case when cited_id like 'PMC%' or cited_id like '10.%' then 'bio' else 'arxiv' end t, count(*)
  from '{OUT}/citations/*.parquet' group by all order by 3 desc""").fetchall())
print("external", con.sql(f"select count(*) from '{OUT}/citations_external/*.parquet'").fetchall())
