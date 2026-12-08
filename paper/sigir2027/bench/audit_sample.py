"""Draws the quality-audit sample: 200 random biomedical papers that have a language-model summary,
from the 2026-09-01 backup (../../release/raw/bio_papers_load.parquet). Fixed seed, so the sample
can be redrawn exactly.

    .venv/bin/python audit_sample.py logs/audit/sample200.jsonl
"""
import json
import random
import sys

import pyarrow.compute as pc
import pyarrow.parquet as pq

sys.path.insert(0, "../../release")
from pgtext import pg_array  # noqa: E402

SRC ="../../release/raw/bio_papers_load.parquet"
COLS = ["id", "source", "title", "abstract", "tldr", "contribution", "findings", "paper_type", "entities"]
N, SEED = 200, 20261120

t = pq.read_table(SRC, columns=["id", "tldr"])
ids = t.filter(pc.invert(pc.is_null(t["tldr"])))["id"].to_pylist()
print(f"{t.num_rows:,} biomedical papers, {len(ids):,} with a summary")
pick = set(random.Random(SEED).sample(sorted(ids), N))

rows = pq.read_table(SRC, columns=COLS, filters=[("id", "in", list(pick))]).to_pylist()
order = sorted(pick)
random.Random(SEED + 1).shuffle(order)  # hand-check the first 50 of this order
by_id = {r["id"]: r for r in rows}
with open(sys.argv[1], "w") as out:
    for i, pid in enumerate(order):
        r = by_id[pid]
        r["findings"] = pg_array(r["findings"]) or []
        r["entities"] = json.loads(r["entities"]) if r["entities"] else {}
        out.write(json.dumps({"n": i, **r}) + "\n")
print(f"wrote {len(order)} papers to {sys.argv[1]}")
