"""arXiv papers of the snapshot joined to arXiv's own metadata (CC0, Hugging Face mirror
librarian-bots/arxiv-metadata-snapshot of 2026-10-27): authors, DOI, journal reference, categories,
license, and the date of the first version (the database keeps the latest version's date).

    ../sigir2027/bench/.venv/bin/python arxiv_table.py raw/arxiv_papers.parquet
"""
import sys

import duckdb

con = duckdb.connect()
con.sql("""
create table ours as
select column0 as id, column1 as title, column2 as abstract, column4 as db_date
from read_csv('../sigir2027/bench/data/abstracts/arxiv.csv.gz', header=false, quote='"', escape='"', max_line_size=100000000)
""")
# the mirror repeats 93 ids; keep the most recently updated record
con.sql("create table meta as select * from 'raw/arxiv_meta/*.parquet' qualify row_number() over (partition by id order by update_date desc) = 1")
con.sql(f"""
copy (
  select o.id,
         coalesce(m.title, o.title) as title,
         m.authors_parsed,
         m.authors as authors_raw,
         coalesce(m.abstract, o.abstract) as abstract,
         strptime(m.versions[1].created, '%a, %d %b %Y %H:%M:%S GMT')::date as first_version_date,
         strptime(m.versions[-1].created, '%a, %d %b %Y %H:%M:%S GMT')::date as latest_version_date,
         len(m.versions) as n_versions,
         try_cast(o.db_date as date) as db_date,
         nullif(m.doi, 'None') as doi,
         nullif(m."journal-ref", 'None') as journal_ref,
         m.categories,
         m.license as license_url,
         m.id is not null as in_arxiv_metadata
  from ours o left join meta m on m.id = o.id
) to '{sys.argv[1]}' (format parquet, compression zstd)
""")
print(con.sql(f"""select count(*) as papers, count(*) filter (where in_arxiv_metadata) as matched,
  count(*) filter (where license_url is null and in_arxiv_metadata) as no_license,
  count(*) filter (where first_version_date <> db_date) as date_differs
  from '{sys.argv[1]}'""").fetchall())
print(con.sql(f"select license_url, count(*) n from '{sys.argv[1]}' group by 1 order by n desc").fetchall())
