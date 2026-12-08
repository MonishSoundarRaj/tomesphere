"""Identifier map for scoring: every id of a Jan-May 2026 paper (release id, DOI, PMCID, PMID, arXiv id, OpenAlex id)
-> its release id, so answers from any back end (Tomesphere, Europe PMC, OpenAlex) are scored alike.

    .venv/bin/python -u tomebench/window_ids.py
"""
from common import OUT, connect

con = connect()
rows = con.sql("""select w.id, p.doi, p.pmcid, p.pmid, p.arxiv_id, p.openalex_id from win w join papers p using (id)""").fetchall()
out = {}
for pid, doi, pmcid, pmid, arxiv, oa in rows:
    for k in (pid, pid.lower(), (doi or "").lower(), (pmcid or "").upper(), f"pmid:{pmid}" if pmid else "", arxiv or "",
              (oa or "").rsplit("/", 1)[-1]):
        if k and k not in out:
            out[k] = pid
with open(f"{OUT}/window_ids.tsv", "w") as f:
    for k, v in out.items():
        f.write(f"{k}\t{v}\n")
print(f"{len(rows):,} window papers, {len(out):,} identifiers")
