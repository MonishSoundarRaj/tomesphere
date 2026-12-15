"""Papers and released full texts per field (2026-12-14), for the composition figure of the ICML paper.

Biomedical papers are grouped by their OpenAlex field (`papers.field`); arXiv papers by the archive of their primary
category (`categories[1]`), since 1.35M of them have no OpenAlex field. Full text means a non-empty body_md, as in
count_release.py.

    ../sigir2027/bench/.venv/bin/python field_counts.py      # writes logs/field_counts.json
"""
import json
import os

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = f"{HERE}/dist"
ARXIV = {  # primary archive -> group; old archive names go with their successors
    "Computer science": ["cs", "cmp-lg"],
    "Mathematics": ["math", "alg-geom", "q-alg", "dg-ga", "funct-an"],
    "Condensed matter": ["cond-mat", "mtrl-th", "supr-con"],
    "Astrophysics": ["astro-ph"],
    "High-energy physics": ["hep-ph", "hep-th", "hep-ex", "hep-lat"],
    "Quantum physics": ["quant-ph"],
    "Other physics": ["physics", "gr-qc", "nucl-th", "nucl-ex", "nlin", "math-ph", "chao-dyn", "solv-int", "patt-sol",
                      "adap-org", "comp-gas", "chem-ph", "atom-ph", "acc-phys", "plasm-ph", "ao-sci"],
    "Electrical engineering": ["eess"],
    "Statistics": ["stat", "bayes-an"],
    "Quantitative biology": ["q-bio"],
    "Economics and finance": ["q-fin", "econ"],
}


def main():
    db = duckdb.connect()
    ft = " union ".join(f"select id from '{DIST}/{t}/*.parquet' where length(trim(coalesce(body_md, ''))) > 0"
                        for t in ("fulltext", "fulltext_nc", "fulltext_arxiv"))
    db.execute(f"create temp table ft as {ft}")
    group = "case " + " ".join(f"when split_part(categories[1], '.', 1) in ({', '.join(repr(a) for a in v)}) then {k!r}"
                               for k, v in ARXIV.items()) + " else 'Other' end"
    rows = db.execute(f"""
        select case when source = 'arxiv' then 'arxiv' else 'bio' end,
               case when source = 'arxiv' then {group} else coalesce(nullif(field, ''), 'No OpenAlex field') end,
               count(*), count(ft.id)
        from '{DIST}/papers/*.parquet' p left join ft using (id) group by all""").fetchall()
    out = {"bio": {}, "arxiv": {}}
    for dom, g, n, f in rows:
        out[dom][g] = {"papers": n, "fulltext": f}
    json.dump(out, open(f"{HERE}/logs/field_counts.json", "w"), indent=1)
    for dom in ("bio", "arxiv"):
        tot = sum(v["papers"] for v in out[dom].values())
        print(dom, f"{tot:,} papers,", f"{sum(v['fulltext'] for v in out[dom].values()):,} full texts,", len(out[dom]), "rows")


if __name__ == "__main__":
    main()
