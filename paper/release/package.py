"""Final layout of the release in dist/, after assemble.py, build_citations.py and the full-text fetches:

  papers/ summaries/ entities_llm/ entities_pubtator/ links/ abstracts_nc/   one folder per table, <=1 GB files
  fulltext/ fulltext_nc/      biomedical full text by license tier (out/fulltext, out/fulltext_rx)
  fulltext_arxiv/             arXiv full text of CC-licensed papers, with license_tier and text_source (ar5iv or arxiv.org/html)
  sample/                     10,000 random papers with every table restricted to them
  SHA256SUMS

    ../sigir2027/bench/.venv/bin/python package.py dist
"""
import glob
import hashlib
import os
import sys

import duckdb

dist = sys.argv[1].rstrip("/")
con = duckdb.connect()
con.sql("set preserve_insertion_order = false")
# capped so the run cannot starve the Mac of memory or fill the disk; it errors out instead
con.sql("set memory_limit = '16GB'")
con.sql("set max_temp_directory_size = '60GB'")
con.sql("set threads = 4")
OPT = "format parquet, compression zstd, row_group_size 20000, file_size_bytes '1GB', overwrite true"

for t in ("papers", "summaries", "entities_llm", "entities_pubtator", "links", "abstracts_nc"):
    # the single {t}.parquet stays until the user OKs deleting it; it is not part of the upload
    if os.path.isdir(f"{dist}/{t}") and glob.glob(f"{dist}/{t}/*.parquet"):
        continue
    con.sql(f"copy (select * from '{dist}/{t}.parquet' order by id) to '{dist}/{t}' ({OPT})")


def copy_text(files, dest, extra=""):
    """Full text is ~100 GB, too big to sort or window on disk: find one row per id from the id column
    alone, then stream the text through a semi join, unsorted."""
    src = f"read_parquet({files}, filename = true, file_row_number = true)"
    con.sql(f"create or replace temp table keep as select unnest(min({{'f': filename, 'r': file_row_number}})) from {src} group by id")
    con.sql(f"""copy (select * exclude (filename, file_row_number) {extra} from {src} t
                      semi join keep k on t.filename = k.f and t.file_row_number = k.r)
                to '{dest}' ({OPT.replace("row_group_size 20000", "row_group_size 2000")})""")


bio = "['out/fulltext/{t}/part-0*.parquet', 'out/fulltext/{t}/part-nlm-*.parquet', 'out/fulltext_rx/{t}/part-*.parquet']"
for t, name in (("open", "fulltext"), ("restricted", "fulltext_nc")):
    copy_text(bio.format(t=t), f"{dist}/{name}")
# ar5iv (KWARC, C-UDA) rendered arXiv up to April 2024; later papers come from arxiv.org/html
copy_text("'out/fulltext/*/part-arxiv-*.parquet'", f"{dist}/fulltext_arxiv",
          """, case when filename like '%/restricted/%' then 'restricted' else 'open' end license_tier,
             case when id like '%/%' or id < '2405' then 'ar5iv' else 'arxiv.org/html' end text_source""")

os.makedirs(f"{dist}/sample", exist_ok=True)
con.sql(f"create temp table s as select id from '{dist}/papers/*.parquet' using sample reservoir(10000 rows) repeatable (20261120)")
for t in ("papers", "summaries", "entities_llm", "entities_pubtator", "links", "abstracts_nc",
          "fulltext", "fulltext_nc", "fulltext_arxiv", "vectors_specter2", "vectors_bge_m3"):
    con.sql(f"copy (select * from '{dist}/{t}/*.parquet' semi join s using (id) order by id) to '{dist}/sample/{t}.parquet' (format parquet, compression zstd)")
con.sql(f"copy (select * from '{dist}/citations/*.parquet' c where citing_id in (select id from s)) to '{dist}/sample/citations.parquet' (format parquet, compression zstd)")

for t in sorted(glob.glob(f"{dist}/*/")):
    rows = con.sql(f"select count(*) from '{t}*.parquet'").fetchall()[0][0]
    print(f"{os.path.basename(t.rstrip('/'))}: {rows:,} rows, {len(glob.glob(t + '*.parquet'))} files", flush=True)

with open(f"{dist}/SHA256SUMS", "w") as f:
    for p in sorted(glob.glob(f"{dist}/*/*.parquet")):
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 24), b""):
                h.update(chunk)
        f.write(f"{h.hexdigest()}  {os.path.relpath(p, dist)}\n")
