"""Re-links the summary step's gene and protein mentions to NCBI Gene with the organism the paper
studies, instead of preferring human genes. The audit found 61% of these links wrong: three in four
were the right gene from the wrong organism, the rest a different gene (mostly ambiguous aliases).

For each paper:
  organisms = the species the paper names (summary-step species links, 97-99% correct in the audit),
              mapped to the reference strain NCBI Gene uses (yeast S288C, E. coli K-12, ...);
              human if the paper names none.
For each mention, within each of those organisms:
  1. official symbol (or the nomenclature authority's symbol or full name) -> that gene, if unique;
  2. otherwise an alias that belongs to exactly one gene of the organism.
  An alias shared by several genes (ERK, p38) is dropped, as are mentions of two characters or fewer.
If several organisms match, the one the abstract names first wins; a mention with no match in any of
the paper's organisms is dropped.

    ../sigir2027/bench/.venv/bin/python fix_genes.py out/entities_llm.parquet out/genes_fixed.parquet
"""
import sys
import unicodedata

import duckdb

GREEK = {"α": "A", "β": "B", "γ": "G", "δ": "D", "ε": "E", "ζ": "Z", "η": "H", "θ": "TH", "ι": "I",
         "κ": "K", "λ": "L", "μ": "M", "ν": "N", "ξ": "X", "ο": "O", "π": "P", "ρ": "R", "σ": "S",
         "τ": "T", "υ": "U", "φ": "F", "χ": "CH", "ψ": "PS", "ω": "O"}
# species-level taxon -> the strain or species NCBI Gene files its genes under
STRAIN = {7215: 7227, 3701: 3702, 4932: 559292, 562: 511145, 1773: 83332, 287: 208964, 1280: 93061,
          1423: 224308, 5833: 36329, 5476: 237561, 4530: 39947, 1313: 170187, 210: 85962, 1351: 226185,
          5811: 508771, 4896: 284812, 6237: 6239, 7954: 7955, 10088: 10090, 10114: 10116}
HUMAN = 9606


def norm(s: str | None) -> str | None:
    if s is None:
        return None
    out = []
    for c in unicodedata.normalize("NFKC", s):
        if c.lower() in GREEK:
            out.append(GREEK[c.lower()])
        elif c.isalnum():
            out.append(c.upper())
    return "".join(out)


def main(entities: str, out: str):
    con = duckdb.connect()
    con.sql("set preserve_insertion_order = false")
    con.create_function("norm", norm, [duckdb.sqltype("VARCHAR")], duckdb.sqltype("VARCHAR"))
    strain = ", ".join(f"({a}, {b})" for a, b in STRAIN.items())
    con.sql(f"create table strain(species bigint, tax bigint); insert into strain values {strain}")

    # the organisms each gene-linked paper names, with where the abstract first names them
    con.sql(f"""
    create table genes as
    select id, type, mention, concept_id as old_concept from '{entities}' where type in ('gene', 'protein')""")
    con.sql(f"""
    create table text as
    select p.id, lower(coalesce(p.title, '') || ' ' || coalesce(p.abstract, '')) as t
    from 'raw/bio_papers_load.parquet' p semi join (select distinct id from genes) g on g.id = p.id""")
    con.sql(f"""
    create table org as
    with s as (
      select e.id, coalesce(st.tax, cast(split_part(e.concept_id, ':', 2) as bigint)) as tax,
             min(nullif(strpos(t.t, lower(e.mention)), 0)) as pos
      from '{entities}' e join text t on t.id = e.id
      left join strain st on st.species = cast(split_part(e.concept_id, ':', 2) as bigint)
      where e.type = 'species' group by all)
    select id, tax, coalesce(pos, 1000000) as pos from s
    union all
    select g.id, {HUMAN}, 0 from (select distinct id from genes) g anti join s on s.id = g.id""")
    taxa = [r[0] for r in con.sql("select distinct tax from org").fetchall()]
    print(f"{len(taxa):,} organisms named by gene-linked papers", flush=True)

    # NCBI Gene keys for those organisms: symbol / authority symbol / authority full name, and aliases
    con.sql("create table want as select unnest($t) as tax", params={"t": taxa})
    con.sql("""
    create table gi as
    select * from read_csv('raw/ncbi_gene/gene_info.gz', delim='\t', header=true, quote='', all_varchar=true)
    where cast("#tax_id" as bigint) in (select tax from want)""")
    con.sql("""
    create table lk as
    select distinct tax, key, gene_id, kind from (
      select cast("#tax_id" as bigint) tax, cast(GeneID as bigint) gene_id, norm(Symbol) key, 'symbol' kind from gi
      union all select cast("#tax_id" as bigint), cast(GeneID as bigint), norm(Symbol_from_nomenclature_authority), 'symbol' from gi
        where Symbol_from_nomenclature_authority <> '-'
      union all select cast("#tax_id" as bigint), cast(GeneID as bigint), norm(Full_name_from_nomenclature_authority), 'symbol' from gi
        where Full_name_from_nomenclature_authority <> '-'
      union all select cast("#tax_id" as bigint), cast(GeneID as bigint), norm(unnest(string_split(Synonyms, '|'))), 'alias' from gi
        where Synonyms <> '-'
    ) where key is not null and length(key) > 2""")
    print("gene keys:", con.sql("select count(*) from lk").fetchall()[0][0], flush=True)

    con.sql(f"""
    copy (
      with m as (select distinct id, type, mention, norm(mention) key from genes),
      c as (  -- per mention and organism: genes matched by symbol, and by alias
        select m.id, m.type, m.mention, o.tax, o.pos,
               list(distinct lk.gene_id) filter (where lk.kind = 'symbol') sym,
               list(distinct lk.gene_id) filter (where lk.kind = 'alias') ali
        from m join org o on o.id = m.id join lk on lk.tax = o.tax and lk.key = m.key
        where length(m.key) > 2 group by all),
      r as (
        select id, type, mention, tax, pos,
               case when len(sym) = 1 then sym[1] when coalesce(len(sym), 0) = 0 and len(ali) = 1 then ali[1] end gene_id,
               case when len(sym) = 1 then 'symbol' else 'alias' end how,
               case when len(sym) = 1 then 0 else 1 end rank
        from c),
      best as (
        select *, row_number() over (partition by id, type, mention order by rank, pos, tax) k
        from r where gene_id is not null)
      select id, type, mention, 'NCBIGene:' || gene_id as concept_id, 'NCBITaxon:' || tax as organism, how
      from best where k = 1
    ) to '{out}' (format parquet, compression zstd)""")
    before = con.sql("select count(*), count(distinct id) from genes").fetchall()[0]
    after = con.sql(f"select count(*), count(distinct id) from '{out}'").fetchall()[0]
    same = con.sql(f"select count(*) from '{out}' f join genes g using (id, type, mention) where f.concept_id = g.old_concept").fetchall()[0][0]
    print(f"links {before[0]:,} -> {after[0]:,}; papers {before[1]:,} -> {after[1]:,}; unchanged links {same:,}")
    print(con.sql(f"select organism, count(*) n from '{out}' group by 1 order by n desc limit 12").fetchall())
    print(con.sql(f"select how, count(*) from '{out}' group by 1").fetchall())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
