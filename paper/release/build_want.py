"""Which biomedical papers' full text the release may include, with their license and tier:
PMC from NLM's metadata (raw/pmc/licenses.jsonl), bioRxiv/medRxiv from api.biorxiv.org
(raw/rxiv/licenses.jsonl, latest version), eLife and F1000Research under their publishers' CC BY.

    ../sigir2027/bench/.venv/bin/python build_want.py out/fulltext_want_pmc.parquet pmc
    ../sigir2027/bench/.venv/bin/python build_want.py out/fulltext_want_rest.parquet biorxiv medrxiv elife f1000
"""
import sys

import duckdb

from licenses import from_pmc, from_rxiv, tier

con = duckdb.connect()
V = duckdb.sqltype("VARCHAR")
con.create_function("lic_pmc", lambda c: from_pmc(c, None), [V], V, null_handling="special")
con.create_function("lic_rxiv", from_rxiv, [V], V, null_handling="special")
con.create_function("tier", tier, [V], V, null_handling="special")
out, sources = sys.argv[1], sys.argv[2:]


def sql_list(xs: list[str]) -> str:
    return ", ".join("'" + x + "'" for x in xs)


parts = []
if "pmc" in sources:
    parts.append("""
      select id, 'pmc' as source, lic_pmc(any_value(license_code)) as license
      from read_json('raw/pmc/licenses.jsonl', format='newline_delimited',
                     columns={id: 'varchar', status: 'varchar', license_code: 'varchar'})
      where status = 'ok' group by id""")
rx = [s for s in sources if s in ("biorxiv", "medrxiv")]
if rx:
    parts.append(f"""
      select p.id, p.source, lic_rxiv(l.license) as license
      from 'raw/bio_papers_load.parquet' p
      join (select lower(doi) doi, arg_max(license, try_cast(version as int)) license
            from read_json('raw/rxiv/licenses.jsonl', format='newline_delimited',
                           columns={{doi: 'varchar', version: 'varchar', license: 'varchar'}})
            where doi is not null group by 1) l on l.doi = lower(p.id)
      where p.source in ({sql_list(rx)})""")
pub = [s for s in sources if s in ("elife", "f1000")]
if pub:
    parts.append(f"select id, source, 'CC-BY' as license from 'raw/bio_papers_load.parquet' where source in ({sql_list(pub)})")
con.sql(f"""
copy (select id, source, license, tier(license) as tier from ({' union all '.join(parts)}) where tier(license) <> 'none')
to '{out}' (format parquet)""")
print(con.sql(f"select source, tier, license, count(*) from '{out}' group by all order by 4 desc").fetchall())
