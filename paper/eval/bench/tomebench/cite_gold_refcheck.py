"""Are the biomedical cite gold edges real? (2026-11-26) Edges found only in our parsed reference lists (not in OpenAlex)
are the ones Europe PMC's citation lists most often lack, so each is checked against the citing paper's reference
entry: the entry with the cited paper's DOI or PMID must name it (at least half of its title's words of 4+ letters).

    .venv/bin/python tomebench/cite_gold_refcheck.py | tee logs/diag/cite_gold_refcheck.txt
"""
import json
import os
import re
import sys
from collections import Counter

import duckdb

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT  # noqa: E402


def words(s):
    return set(re.findall(r"[a-z]{4,}", (s or "").lower()))


def main():
    qs = [json.loads(line) for line in open(f"{OUT}/cite.jsonl")]
    c = duckdb.connect()
    c.execute("create temp table e(g varchar, cited varchar)")
    c.executemany("insert into e values (?,?)", sorted({(g, q[k]) for q in qs if q["domain"] == "bio" for g in q["gold"]
                                                        for k in ("paper_a", "paper_b")}))
    print("biomedical gold edges by source (openalex, references, n):",
          c.sql(f"""select coalesce(x.from_openalex, false), coalesce(x.from_references, false), count(*) from e
                    left join read_parquet('{DIST}/citations/*.parquet') x on x.citing_id = e.g and x.cited_id = e.cited
                    group by all order by 3 desc""").fetchall())
    c.sql(f"""create temp table ref_only as select e.* from e join read_parquet('{DIST}/citations/*.parquet') x
              on x.citing_id = e.g and x.cited_id = e.cited where x.from_references and not x.from_openalex""")
    cited = {r[0]: r[1:] for r in c.sql(f"""select id, title, lower(doi), pmid, lower(published_doi) from
                                           read_parquet('{DIST}/papers/*.parquet') where id in (select cited from ref_only)""").fetchall()}
    refs = {}
    for t in ("fulltext", "fulltext_nc"):
        for pid, rl in c.sql(f"""select id, "references" from read_parquet('{DIST}/{t}/*.parquet')
                                 where id in (select g from ref_only)""").fetchall():
            refs[pid] = rl or []
    res, odd = Counter(), []
    for g, cd in c.sql("select g, cited from ref_only order by all").fetchall():
        title, doi, pmid, pdoi = cited[cd]
        if g not in refs:
            res["citing paper's text not in the release"] += 1
            continue
        m = [r for r in refs[g] if (doi and (r.get("doi") or "").lower() == doi) or (pdoi and (r.get("doi") or "").lower() == pdoi)
             or (pmid and str(r.get("pmid") or "") == str(pmid)) or (doi and doi in (r.get("text") or "").lower())]
        if not m:
            res["no reference entry with the cited paper's id"] += 1
            odd.append((g, cd, "no entry"))
            continue
        ov = max(len(words(title) & words(r.get("text"))) / max(1, len(words(title))) for r in m)
        if ov >= 0.5:
            res["entry names the cited paper"] += 1
        else:
            res["entry has the id, text differs"] += 1
            odd.append((g, cd, round(ov, 2), title[:60], (m[0].get("text") or "")[:90].replace("\n", " ")))
    print(f"references-only edges: {sum(res.values())}", dict(res))
    for o in odd:
        print("  ", o)


if __name__ == "__main__":
    main()
