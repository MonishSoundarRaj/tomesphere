"""arXiv link tables for the release, from the live database's arXiv-only fields (raw/arxiv_links.jsonl, made by
`neon_arxiv.py raw/arxiv_links.jsonl links`):

  dist/arxiv_pwc/      CC BY-SA 4.0 (Papers with Code): GitHub repositories, tasks, methods
  dist/arxiv_links/    ODC-By: Hugging Face models, datasets and Spaces, videos, venue (DBLP, not CoRR)
  dist/arxiv_reviews/  CC BY 4.0 (OpenReview terms of use): decision, and rating and confidence of each review.
                       The site stored only the first 500 characters of each review's strengths and weaknesses
                       (86% are cut), so that text is left out.

The site's `benchmarks` field (results extracted in the 2024 build) is left out: it was never shown on the site.

Method names that are spam (support-number and travel scams posted to Papers with Code) are dropped.

    ../sigir2027/bench/.venv/bin/python -u build_arxiv_links.py raw/arxiv_links.jsonl dist
"""
import json
import os
import re
import sys

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

src, dist = sys.argv[1], sys.argv[2].rstrip("/")
SPAM = re.compile(
    r"(?i)(@|\|\||[{}*]|\+\s?1|\?|customer\s*(service|care|support)|expedia|expedi-?a|airline|airways|flight|"
    r"how (do|can|to) i\b|ways to|refund|reservation|helpline|hotline|coinbase|crypto|bitcoin|dogecoin|solana|usd coin|"
    r"binance|wallet|office in|phone|call\b|contact|\d{3}[-.\s]\d{3}[-.\s]\d{4}|[\U0001D400-\U0001D7FF]|quickbooks|"
    r"guide\)|\(usa|microsoft (support|services)|tech support|metamask|travelocity|24/7|you need it most|proven options|"
    r"\|| \+?\d{2,}[-\s]?\d{6,}|\d{8,}|casino|spells?\b|voodoo|astrolog|black magic|escort|betting|loan\b|whatsapp)")
NUM = re.compile(r"^\s*(-?\d+(?:\.\d+)?)")


def num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    m = NUM.match(str(v or ""))
    return float(m.group(1)) if m else None


def year(v):
    m = re.search(r"\b(19|20)\d{2}\b", str(v or ""))
    return int(m.group(0)) if m else None


def objs(v):
    return [x for x in (v or []) if isinstance(x, dict)]


def s(v):
    return None if v in (None, "") else str(v)


HF = pa.list_(pa.struct([("id", pa.string()), ("likes", pa.int64()), ("downloads", pa.int64())]))
PWC = pa.schema([
    ("id", pa.string()),
    ("github_repos", pa.list_(pa.struct([("url", pa.string()), ("framework", pa.string()), ("is_official", pa.bool_())]))),
    ("tasks", pa.list_(pa.string())),
    ("methods", pa.list_(pa.string())),
])
LINKS = pa.schema([
    ("id", pa.string()), ("hf_models", HF), ("hf_datasets", HF), ("hf_spaces", HF),
    ("videos", pa.list_(pa.struct([("url", pa.string()), ("title", pa.string()), ("channel", pa.string()), ("source", pa.string())]))),
    ("venue", pa.string()), ("venue_year", pa.int32()), ("venue_type", pa.string()),
])
REVIEWS = pa.schema([
    ("id", pa.string()), ("decision", pa.string()),
    ("reviews", pa.list_(pa.struct([("rating", pa.float64()), ("confidence", pa.float64())]))),
])

pwc, links, reviews, spam = [], [], [], 0
for line in open(src):
    if not line.startswith('{"id"'):
        continue
    r = json.loads(line)
    methods = [m.get("name") if isinstance(m, dict) else m for m in (r.get("methods") or [])]
    kept = [m for m in methods if m and not SPAM.search(m)]
    spam += len([m for m in methods if m]) - len(kept)
    p = {
        "id": r["id"],
        "github_repos": [{"url": s(g.get("url")), "framework": s(g.get("framework")), "is_official": g.get("is_official")}
                         for g in objs(r.get("github_repos")) if g.get("url")],
        "tasks": [t for t in (r.get("tasks") or []) if isinstance(t, str) and t],
        "methods": kept,
    }
    if p["github_repos"] or p["tasks"] or p["methods"]:
        pwc.append(p)
    venue = r.get("venue") if r.get("venue") not in (None, "", "CoRR") else None
    hf = {k: [{"id": s(h.get("id")), "likes": h.get("likes"), "downloads": h.get("downloads")} for h in objs(r.get(k)) if h.get("id")]
          for k in ("hf_models", "hf_datasets", "hf_spaces")}
    rv = [{"rating": num(x.get("rating")), "confidence": num(x.get("confidence"))} for x in objs(r.get("reviews"))]
    rv = [x for x in rv if any(v is not None for v in x.values())]
    if rv or r.get("review_decision"):
        reviews.append({"id": r["id"], "decision": s(r.get("review_decision")), "reviews": rv})
    lk = {
        "id": r["id"], **hf,
        "videos": [{"url": s(v.get("url")), "title": s(v.get("title")), "channel": s(v.get("channel")), "source": s(v.get("source"))}
                   for v in objs(r.get("videos")) if v.get("url")],
        "venue": venue, "venue_year": year(r.get("venue_year")) if venue else None,
        "venue_type": s(r.get("venue_type")) if venue else None,
    }
    if any(lk[k] for k in ("hf_models", "hf_datasets", "hf_spaces", "videos", "venue")):
        links.append(lk)

for name, rows, schema in (("arxiv_pwc", pwc, PWC), ("arxiv_links", links, LINKS), ("arxiv_reviews", reviews, REVIEWS)):
    os.makedirs(f"{dist}/{name}", exist_ok=True)
    rows.sort(key=lambda x: x["id"])
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), f"{dist}/{name}/data_0.parquet", compression="zstd",
                   row_group_size=20000)
    sample = f"{dist}/sample/{name}.parquet"
    duckdb.sql(f"copy (select * from '{dist}/{name}/data_0.parquet' semi join '{dist}/sample/papers.parquet' using (id) order by id) "
               f"to '{sample}' (format parquet, compression zstd)")
    print(f"{name}: {len(rows):,} papers; sample {duckdb.sql(f'select count(*) from {chr(39)}{sample}{chr(39)}').fetchall()[0][0]}")
print(f"spam method names dropped: {spam:,}")
con = duckdb.connect()
print(con.sql(f"""select count(*) filter (where len(github_repos) > 0) repos, count(*) filter (where len(tasks) > 0) tasks,
  count(*) filter (where len(methods) > 0) methods from '{dist}/arxiv_pwc/*.parquet'""").fetchall())
print(con.sql(f"""select count(*) filter (where len(hf_models) > 0) models, count(*) filter (where len(hf_datasets) > 0) datasets,
  count(*) filter (where len(hf_spaces) > 0) spaces, count(*) filter (where len(videos) > 0) videos, count(venue) venue
  from '{dist}/arxiv_links/*.parquet'""").fetchall())
print(con.sql(f"""select count(*), count(decision), count(*) filter (where len(reviews) > 0), sum(len(reviews))
  from '{dist}/arxiv_reviews/*.parquet'""").fetchall())
