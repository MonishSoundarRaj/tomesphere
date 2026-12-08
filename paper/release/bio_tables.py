"""Our layers for the biomedical papers, from the 2026-09-01 backup (raw/bio_papers_load.parquet):

  summaries.parquet     id, tldr, contribution, findings, paper_type (Qwen3-32B, from title + abstract)
  entities_llm.parquet  id, type, mention, concept_id, mesh_id: the summary step's entities after exact
                        normalization (NCBIGene, NCBITaxon, PubChem CID, MONDO)
  links.parquet         id, kind, target: ClinicalTrials.gov, PDB and COD ids found in the text and kept
                        only if the authority lists them, and Zenodo records related to the paper

    ../sigir2027/bench/.venv/bin/python bio_tables.py out/
"""
import sys

import duckdb

from pgtext import pg_array as parse_pg_array

out = sys.argv[1].rstrip("/")
SRC = "'raw/bio_papers_load.parquet'"
con = duckdb.connect()
con.sql("set preserve_insertion_order = false")
con.create_function("pg_text_array", parse_pg_array, [duckdb.sqltype("VARCHAR")], duckdb.sqltype("VARCHAR[]"))


def pg_array(col: str) -> str:
    """Postgres text array to a DuckDB list; the ids in these arrays never need quoting."""
    return f"list_filter(string_split(trim({col}, '{{}}'), ','), lambda x: x <> '')"


con.sql(f"""
copy (
  select id, tldr, contribution, pg_text_array(findings) as findings, paper_type
  from {SRC} where tldr is not null
) to '{out}/summaries.parquet' (format parquet, compression zstd)
""")

con.sql(f"""
copy (
  with e as (
    select id, t.type, unnest(from_json(json_extract(entities::json, '$.' || t.type), '["JSON"]')) as ent
    from {SRC}, (values ('genes'), ('proteins'), ('chemicals'), ('diseases'), ('species')) t(type)
    where entities is not null
  )
  select id,
         case type when 'species' then 'species' else rtrim(type, 's') end as type,
         ent->>'mention' as mention,
         case type when 'genes' then 'NCBIGene:' || (ent->>'gene_id')
                   when 'proteins' then 'NCBIGene:' || (ent->>'gene_id')
                   when 'chemicals' then 'PubChem.CID:' || (ent->>'cid')
                   when 'diseases' then ent->>'mondo_id'
                   when 'species' then 'NCBITaxon:' || (ent->>'taxon_id') end as concept_id,
         nullif(ent->>'mesh', 'None') as mesh_id
  from e
) to '{out}/entities_llm.parquet' (format parquet, compression zstd)
""")

con.sql(f"""
copy (
  select id, 'clinicaltrials' as kind, unnest({pg_array('nct_ids')}) as target from {SRC} where nct_ids is not null
  union all
  select id, 'pdb', unnest({pg_array('pdb_ids')}) from {SRC} where pdb_ids is not null
  union all
  select id, 'cod', unnest({pg_array('cod_ids')}) from {SRC} where cod_ids is not null
  union all
  select id, 'zenodo', d->>'doi' from (
    select id, unnest(from_json(datasets::json, '["JSON"]')) as d from {SRC} where datasets is not null)
  where (d->>'doi') like '10.5281/zenodo.%'
) to '{out}/links.parquet' (format parquet, compression zstd)
""")

for name in ("summaries", "entities_llm", "links"):
    print(name, con.sql(f"select count(*), count(distinct id) from '{out}/{name}.parquet'").fetchall()[0])
print(con.sql(f"select type, count(distinct id), count(*) from '{out}/entities_llm.parquet' group by 1 order by 2 desc").fetchall())
print(con.sql(f"select kind, count(distinct id), count(*) from '{out}/links.parquet' group by 1 order by 2 desc").fetchall())
