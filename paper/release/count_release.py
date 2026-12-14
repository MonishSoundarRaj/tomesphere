"""Count the release from the files themselves (written 2026-12-13): logs/counts.json and a printed table.

Every number quoted in the paper, the dataset card, the GitHub README, Kaggle or a post should come from here.
"Full text" means a non-empty body_md; rows without one are scanned or abstract-only records.

    ../sigir2027/bench/.venv/bin/python count_release.py      # from paper/release, a few minutes (reads every body)
"""
import json
import os

import duckdb
import pyarrow.parquet as pq

HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "dist")
TABLES = ["papers", "abstracts_nc", "summaries", "entities_llm", "entities_pubtator", "links", "arxiv_pwc",
          "arxiv_links", "arxiv_reviews", "citations", "citations_external", "fulltext", "fulltext_nc",
          "fulltext_arxiv", "vectors_specter2", "vectors_bge_m3"]
FULLTEXT = ["fulltext", "fulltext_nc", "fulltext_arxiv"]


def files(t):
    return f"'{DIST}/{t}/*.parquet'"


def main():
    db = duckdb.connect()
    c = {"rows": {t: sum(pq.ParquetFile(os.path.join(DIST, t, f)).metadata.num_rows
                         for f in os.listdir(os.path.join(DIST, t)) if f.endswith(".parquet")) for t in TABLES}}
    c["papers_by_source"] = dict(db.execute(f"select source, count(*) from {files('papers')} group by 1 order by 2 desc")
                                 .fetchall())
    c["links_by_kind"] = {k: {"links": n, "papers": p} for k, n, p in db.execute(
        f"select kind, count(*), count(distinct id) from {files('links')} group by 1 order by 2 desc").fetchall()}
    body = {}
    for t in FULLTEXT:
        body[t] = dict(zip(["rows", "with_body"], db.execute(
            f"select count(*), count(*) filter (where length(trim(coalesce(body_md, ''))) > 0) from {files(t)}"
        ).fetchone()))
    c["fulltext"] = body
    c["fulltext_with_body"] = {
        "biomedical": body["fulltext"]["with_body"] + body["fulltext_nc"]["with_body"],
        "arxiv": body["fulltext_arxiv"]["with_body"],
        "distinct_ids": db.execute("select count(distinct id) from (" + " union all ".join(
            f"select id from {files(t)} where length(trim(coalesce(body_md, ''))) > 0" for t in FULLTEXT) + ")"
        ).fetchone()[0]}
    c["fulltext_with_body"]["total"] = c["fulltext_with_body"]["biomedical"] + c["fulltext_with_body"]["arxiv"]
    c["biomedical_papers"] = c["rows"]["papers"] - c["papers_by_source"].get("arxiv", 0)
    # the card's "Known gaps" paragraph
    q = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
    p, e = files("papers"), files("citations")
    c["gaps"] = {
        "biomedical_text_licensed": q(f"select count(*) from {p} where source <> 'arxiv' "
                                      "and license_tier in ('open', 'restricted')"),
        "arxiv_cc_licensed": q(f"select count(*) from {p} where source = 'arxiv' and (license like 'CC%' or license = 'PD')"),
        "arxiv_no_openalex": q(f"select count(*) from {p} where source = 'arxiv' and openalex_id is null"),
        "elife_with_openalex": q(f"select count(*) from {p} where source = 'elife' and openalex_id is not null"),
        "no_specter2": c["rows"]["papers"] - c["rows"]["vectors_specter2"],
        "edges_in_openalex": q(f"select count(*) from {e} where from_openalex"),
        "edges_only_references": q(f"select count(*) from {e} where not from_openalex"),
        "papers_with_parsed_refs_arxiv": q(f"select count(distinct citing_id) from {e} c join {p} a on a.id = c.citing_id "
                                           "where c.from_references and a.source = 'arxiv'"),
        "papers_with_parsed_refs_bio": q(f"select count(distinct citing_id) from {e} c join {p} a on a.id = c.citing_id "
                                         "where c.from_references and a.source <> 'arxiv'"),
        # the paper's "reference lists of 6.75M papers" = 1.75M arXiv (input deleted 2026-12-08, not in the release;
        # papers_with_parsed_refs_arxiv is a lower bound) + 5.00M biomedical full texts with a reference list
        "bio_fulltexts_with_reference_list": q("select count(*) filter (where len(\"references\") > 0) from read_parquet(["
                                               + ", ".join(files(t) for t in ("fulltext", "fulltext_nc")) + "])"),
        "edges_arxiv_arxiv": q(f"select count(*) from {e} c join {p} a on a.id = c.citing_id "
                               f"join {p} b on b.id = c.cited_id where a.source = 'arxiv' and b.source = 'arxiv'"),
    }
    c["dist_bytes"] = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(DIST) for f in fs)

    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    json.dump(c, open(os.path.join(HERE, "logs", "counts.json"), "w"), indent=1)
    for t, n in c["rows"].items():
        print(f"{t:20s} {n:>13,}")
    print("papers by source  ", {k: f"{v:,}" for k, v in c["papers_by_source"].items()})
    print("biomedical papers ", f"{c['biomedical_papers']:,}")
    print("links by kind     ", c["links_by_kind"])
    for t, v in body.items():
        print(f"{t:20s} rows {v['rows']:,}, with body {v['with_body']:,}")
    print("full text w/ body ", {k: f"{v:,}" for k, v in c["fulltext_with_body"].items()})
    print("card known gaps   ", {k: f"{v:,}" for k, v in c["gaps"].items()})
    print("dist size          %.1f GB" % (c["dist_bytes"] / 1e9))


if __name__ == "__main__":
    main()
