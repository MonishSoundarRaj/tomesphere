"""Cite gold vs the reference lists: every window paper whose parsed references hold both papers of a question, matched by
DOI (the reference's DOI field, or a DOI in its text) or by arXiv id in its text. Measures how complete the citations-table
gold is.

    .venv/bin/python tomebench/cite_textscan.py | tee logs/diag/tb_cite_textscan.txt
Writes data/tomebench/cite_textscan.json: question id -> {"refs": [papers citing both], "missed_by_gold": [...]}.
"""
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT, connect, read_jsonl  # noqa: E402


def main():
    qs = read_jsonl(f"{OUT}/cite.jsonl")
    con = connect()
    targets = sorted({q[k] for q in qs for k in ("paper_a", "paper_b")})
    con.execute("create temp table t(id varchar)")
    con.executemany("insert into t values (?)", [(p,) for p in targets])
    keys = {}  # doi or arXiv id (lower case) -> cited paper
    for pid, doi, pdoi, arx in con.sql(f"select p.id, lower(p.doi), lower(p.published_doi), p.arxiv_id from "
                                       f"read_parquet('{DIST}/papers/*.parquet') p join t using (id)").fetchall():
        for k in (doi, pdoi, arx.lower() if arx else None, pid.lower()):
            if k:
                keys[k] = pid
    con.execute("create temp table k(key varchar, pid varchar)")
    con.executemany("insert into k values (?, ?)", list(keys.items()))
    cites = defaultdict(set)  # citing window paper -> cited targets
    for t in ("fulltext", "fulltext_arxiv"):
        rows = con.sql(f"""
            with r as (
              select f.id, lower(coalesce(x.r.doi, '')) as doi, lower(coalesce(x.r.text, '')) as txt
              from read_parquet('{DIST}/{t}/*.parquet') f join win using (id), unnest(f."references") as x(r)),
            toks as (
              select id, doi as key from r where doi <> ''
              union all select id, unnest(regexp_extract_all(txt, '10\\.\\d{{4,9}}/[^\\s,;)\\]]+')) from r
              union all select id, unnest(regexp_extract_all(txt, '(\\d{{4}}\\.\\d{{4,5}})')) from r)
            select distinct toks.id, k.pid from toks join k on rtrim(toks.key, '.') = k.key""").fetchall()
        for cid, pid in rows:
            cites[cid].add(pid)
    out, missed = {}, 0
    for q in qs:
        both = sorted(c for c, s in cites.items() if q["paper_a"] in s and q["paper_b"] in s)
        extra = sorted(set(both) - set(q["gold"]))
        out[q["id"]] = {"refs": both, "missed_by_gold": extra, "gold_not_in_refs": sorted(set(q["gold"]) - set(both))}
        missed += len(extra)
    json.dump(out, open(f"{OUT}/cite_textscan.json", "w"), indent=0)
    n = sum(len(q["gold"]) for q in qs)
    print(f"gold {n}; found in reference lists {sum(len(set(v['refs']) & set(q['gold'])) for q, v in zip(qs, out.values()))}; "
          f"citing both but not in gold: {missed} ({sum(1 for v in out.values() if v['missed_by_gold'])} of {len(qs)} questions)")
    for dom in ("arxiv", "bio"):
        sub = [q for q in qs if q["domain"] == dom]
        print(f"  {dom}: gold {sum(len(q['gold']) for q in sub)}, missed {sum(len(out[q['id']]['missed_by_gold']) for q in sub)}")


if __name__ == "__main__":
    main()
