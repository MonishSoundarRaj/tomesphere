"""OpenAlex fields (with reference lists) and the summary-step fields (tldr, contribution, findings, paper type) of the arXiv
papers, which exist only in the live database (the biomedical ones are
in the backup). Fetched by primary key in batches of 5,000 ids from arxiv.csv.gz, so the live site
sees index lookups, not a table scan. Resumable: batches already in OUT are skipped.

    ../sigir2027/bench/.venv/bin/python neon_arxiv.py raw/arxiv_openalex.jsonl
    ../sigir2027/bench/.venv/bin/python neon_arxiv.py raw/arxiv_links.jsonl links   # code, models, reviews, videos...
"""
import csv
import gzip
import json
import os
import re
import sys
import time

import certifi
import psycopg

csv.field_size_limit(1 << 30)
SRC = "../sigir2027/bench/data/abstracts/arxiv.csv.gz"
COLS = ["id", "openalex_id", "doi", "citation_count", "is_retracted", "language", "primary_topic", "topics", "keywords",
        "tldr", "contribution", "findings", "paper_type", "referenced_works"]
# arXiv-only fields from the 2024 merge (Papers with Code, Hugging Face, OpenReview, DBLP, videos) and the map
LINK_COLS = ["id", "github_repos", "tasks", "methods", "hf_models", "hf_datasets", "hf_spaces", "review_decision", "reviews",
             "videos", "benchmarks", "venue", "venue_year", "venue_type", "entities", "x", "y", "cluster_id", "field_slug"]
BATCH = 5000


def dsn() -> str:
    for line in open("../../paperverse.env"):
        if line.startswith("NEON_DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit("NEON_DATABASE_URL not found")


def main(out: str, cols: list[str] = COLS):
    ids = [r[0] for r in csv.reader(gzip.open(SRC, "rt", encoding="utf-8", newline=""))]
    batches = [ids[i:i + BATCH] for i in range(0, len(ids), BATCH)]
    done = set()
    if os.path.exists(out):
        done = {r["batch"] for r in map(json.loads, open(out)) if "batch" in r}
    print(f"{len(ids):,} arXiv ids, {len(batches)} batches, {len(done)} done", flush=True)
    url = re.sub(r"[?&]channel_binding=[^&]*", "", dsn())
    # the driver's bundled libpq cannot read the macOS certificate store
    with psycopg.connect(url, autocommit=True, sslrootcert=certifi.where()) as conn, open(out, "a") as fh:
        for b, chunk in enumerate(batches):
            if b in done:
                continue
            rows = conn.execute(f"select {', '.join(cols)} from papers where id = any(%s)", (chunk,)).fetchall()
            for r in rows:
                fh.write(json.dumps(dict(zip(cols, r)), default=str) + "\n")
            fh.write(json.dumps({"batch": b, "rows": len(rows)}) + "\n")
            fh.flush()
            if b % 50 == 0:
                print(f"batch {b}: {len(rows)} rows", flush=True)
            time.sleep(0.2)
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], LINK_COLS if sys.argv[2:] == ["links"] else COLS)
