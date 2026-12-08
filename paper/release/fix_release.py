"""In-place fixes to dist/ found by check_release.py, rewriting only the affected files and their SHA256SUMS lines:
  - drop full text of PMC articles that NLM withdrew from open-access distribution (metadata stays in papers)
  - remove email addresses that some sources put inside author names
  - make figure links in body_md relative (figures/pmc/PMC…/x.jpg), so rendering the text never fetches images
    from tomesphere.com; the release has no images

    ../sigir2027/bench/.venv/bin/python -u fix_release.py dist
"""
import csv
import glob
import hashlib
import os
import sys

import duckdb
import pyarrow.compute as pc
import pyarrow.parquet as pq

dist = sys.argv[1].rstrip("/")
IMG = "](https://images.tomesphere.com/"
con = duckdb.connect()
con.sql("set memory_limit = '12GB'")
con.sql("set enable_progress_bar = false")
con.sql("set threads = 4")
con.sql("set preserve_insertion_order = false")
EMAIL = r"\s*[<(]?[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}[>)]?"
withdrawn = [r["PMCID"] for r in csv.DictReader(open("raw/pmc/removed_phe_articles_oa_subset.csv"))]
con.sql("create temp table w (id varchar)")
con.executemany("insert into w values (?)", [[x] for x in withdrawn])
changed = []


def rewrite(path, select):
    tmp = path + ".tmp"
    rg = 2000 if "/fulltext" in path else 20000
    con.sql(f"copy ({select}) to '{tmp}' (format parquet, compression zstd, row_group_size {rg})")
    os.replace(tmp, path)
    changed.append(os.path.relpath(path, dist))


for t in ("fulltext", "fulltext_nc", "sample/fulltext", "sample/fulltext_nc"):
    files = glob.glob(f"{dist}/{t}/*.parquet") if not t.startswith("sample") else [f"{dist}/{t}.parquet"]
    for f in files:
        if con.sql(f"select count(*) from '{f}' semi join w using (id)").fetchall()[0][0]:
            rewrite(f, f"select * from '{f}' anti join w using (id)")

for f in glob.glob(f"{dist}/papers/*.parquet") + [f"{dist}/sample/papers.parquet"]:
    if con.sql(f"select count(*) from '{f}' where regexp_matches(authors::varchar, '{EMAIL}')").fetchall()[0][0]:
        rewrite(f, f"select * replace (list_transform(authors, lambda a: trim(regexp_replace(a, '{EMAIL}', '', 'g'))) as authors) from '{f}' order by id")

# streamed with pyarrow so row order and schema stay as they are
for f in sorted(glob.glob(f"{dist}/fulltext*/*.parquet") + glob.glob(f"{dist}/sample/fulltext*.parquet")):
    if not con.sql(f"select count(*) from '{f}' where contains(body_md, '{IMG}')").fetchall()[0][0]:
        continue
    src = pq.ParquetFile(f)
    col = src.schema_arrow.get_field_index("body_md")
    with pq.ParquetWriter(f + ".tmp", src.schema_arrow, compression="zstd", compression_level=6) as w:
        for b in src.iter_batches(batch_size=2000):
            w.write_batch(b.set_column(col, src.schema_arrow.field(col), pc.replace_substring(b.column(col), IMG, "](")), row_group_size=2000)
    os.replace(f + ".tmp", f)
    changed.append(os.path.relpath(f, dist))
    print("figure links:", os.path.relpath(f, dist), flush=True)

# DuckDB marks columns without nulls as "not null" when it rewrites a file; give every file of a table the schema most
# of its files have, so all shards of a config read with one schema
for folder in sorted(glob.glob(f"{dist}/*/")):
    if folder.rstrip("/").endswith("/sample"):  # one file per table there
        continue
    files = sorted(glob.glob(f"{folder}*.parquet"))
    if not files:  # kit/
        continue
    schemas = [pq.read_schema(f) for f in files]
    ref = max(schemas, key=lambda s: sum(s.equals(x) for x in schemas))
    for f, s in zip(files, schemas):
        if not s.equals(ref):
            rg = 2000 if "/fulltext" in f else 20000
            pq.write_table(pq.read_table(f).cast(ref), f + ".tmp", compression="zstd", compression_level=6, row_group_size=rg)
            os.replace(f + ".tmp", f)
            if os.path.relpath(f, dist) not in changed:
                changed.append(os.path.relpath(f, dist))

sums = dict(reversed(l.split("  ", 1)) for l in open(f"{dist}/SHA256SUMS").read().split("\n") if l)
for rel in changed:
    h = hashlib.sha256()
    with open(f"{dist}/{rel}", "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    sums[rel] = h.hexdigest()
with open(f"{dist}/SHA256SUMS", "w") as f:
    for rel in sorted(sums):
        f.write(f"{sums[rel]}  {rel}\n")
print("rewrote:", changed)
