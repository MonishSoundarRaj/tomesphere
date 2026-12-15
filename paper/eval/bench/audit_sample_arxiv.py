"""Audit sample for the arXiv summaries (made by an OpenAI model from title + abstract): 200 random
arXiv papers that have one, with the same fields as the biomedical sample and no entities, so
audit_judge.py and audit_score.py run on it unchanged.

    .venv/bin/python audit_sample_arxiv.py logs/audit/sample200_arxiv.jsonl
"""
import json
import random
import sys

import duckdb

N, SEED = 200, 20261120
REL = "../../release"

con = duckdb.connect()
rows = con.sql(f"""
select a.id, 'arxiv' as source, p.title, p.abstract, a.tldr, a.contribution, a.findings, a.paper_type
from read_json('{REL}/raw/arxiv_openalex.jsonl', format='newline_delimited',
               columns={{id: 'varchar', tldr: 'varchar', contribution: 'varchar', findings: 'varchar[]', paper_type: 'varchar'}}) a
join '{REL}/raw/arxiv_papers.parquet' p using (id)
where a.tldr is not null
""").fetchall()
cols = ["id", "source", "title", "abstract", "tldr", "contribution", "findings", "paper_type"]
print(f"{len(rows):,} arXiv papers with a summary")
pick = random.Random(SEED).sample(sorted(rows), N)
with open(sys.argv[1], "w") as out:
    for i, r in enumerate(pick):
        p = dict(zip(cols, r))
        out.write(json.dumps({"n": i, **p, "findings": p["findings"] or [], "entities": {}}) + "\n")
print(f"wrote {N} papers to {sys.argv[1]}")
