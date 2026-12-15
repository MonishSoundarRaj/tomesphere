"""Citation edges by the citing paper's year and domain, and where each edge comes from (2026-12-15), for the ICML
appendix figure on citations that only the parsed reference lists hold.

An edge is "OpenAlex" if OpenAlex lists it (whether or not our reference parsing also finds it) and "parsed only" if
only our resolved reference lists hold it, as in count_release.py (gaps.edges_in_openalex, edges_only_references).

    ../sigir2027/bench/.venv/bin/python citations_by_year.py      # writes logs/citations_by_year.json
"""
import json
import os

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = f"{HERE}/dist"


def main():
    db = duckdb.connect()
    rows = db.execute(f"""
        select try_cast(substr(p.date, 1, 4) as int) y, case when p.source = 'arxiv' then 'arxiv' else 'bio' end d,
               count(*) filter (where c.from_openalex), count(*) filter (where c.from_references and not c.from_openalex)
        from '{DIST}/citations/*.parquet' c join '{DIST}/papers/*.parquet' p on p.id = c.citing_id
        group by all order by 1, 2""").fetchall()
    out = [{"year": y, "domain": d, "openalex": a, "parsed_only": b} for y, d, a, b in rows]
    json.dump(out, open(f"{HERE}/logs/citations_by_year.json", "w"), indent=0)
    c = json.load(open(f"{HERE}/logs/counts.json"))
    tot_a, tot_b = sum(r["openalex"] for r in out), sum(r["parsed_only"] for r in out)
    print(f"OpenAlex {tot_a:,} (counts.json {c['gaps']['edges_in_openalex']:,}); parsed only {tot_b:,} "
          f"(counts.json {c['gaps']['edges_only_references']:,})")


if __name__ == "__main__":
    main()
