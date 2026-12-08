"""Pre-upload checks of dist/: (1) licenses, (2) email addresses, (3) loading every config the way the Hub
will, (4) 20 random papers across tables and against the live site, (5) SHA256SUMS.

    ../sigir2027/bench/.venv/bin/python -u check_release.py dist | tee logs/check_release.txt
"""
import csv
import glob
import hashlib
import os
import re
import sys
import urllib.parse
import urllib.request

import duckdb
import pyarrow.parquet as pq
import yaml

from licenses import OPEN, RESTRICTED

dist = sys.argv[1].rstrip("/")
con = duckdb.connect()
con.sql("set memory_limit = '12GB'")
con.sql("set threads = 4")
con.sql("set enable_progress_bar = false")
T = lambda t: f"'{dist}/{t}/*.parquet'"
q = lambda sql: con.sql(sql).fetchall()
problems = []


def check(name, n):
    print(f"  {'OK ' if n == 0 else 'BAD'} {name}: {n:,}", flush=True)
    if n:
        problems.append(name)


print("1. Licenses", flush=True)
con.sql(f"create temp table p as select id, source, license, license_tier, abstract is not null has_abs from {T('papers')}")
o, r = tuple(OPEN), tuple(RESTRICTED)
check("fulltext rows not in papers", q(f"select count(*) from {T('fulltext')} f anti join p using (id)")[0][0])
check("fulltext rows whose paper is not open", q(f"select count(*) from {T('fulltext')} f join p using (id) where p.license_tier <> 'open'")[0][0])
check("fulltext rows with a non-open license", q(f"select count(*) from {T('fulltext')} where license not in {o}")[0][0])
check("fulltext_nc rows whose paper is not restricted", q(f"select count(*) from {T('fulltext_nc')} f join p using (id) where p.license_tier <> 'restricted'")[0][0])
check("fulltext_nc rows with a non-restricted license", q(f"select count(*) from {T('fulltext_nc')} where license not in {r}")[0][0])
check("fulltext_arxiv rows whose tier differs from papers", q(f"select count(*) from {T('fulltext_arxiv')} f join p using (id) where p.license_tier <> f.license_tier or p.source <> 'arxiv'")[0][0])
check("fulltext_arxiv rows without a CC license", q(f"select count(*) from {T('fulltext_arxiv')} f join p using (id) where p.license not in {o + r}")[0][0])
check("non-arXiv abstracts in papers outside the open tier", q("select count(*) from p where has_abs and source <> 'arxiv' and license_tier <> 'open'")[0][0])
check("abstracts_nc rows whose paper is not restricted", q(f"select count(*) from {T('abstracts_nc')} a join p using (id) where p.license_tier <> 'restricted'")[0][0])
withdrawn = [row["PMCID"] for row in csv.DictReader(open("raw/pmc/removed_phe_articles_oa_subset.csv"))]
con.sql("create temp table w (id varchar)")
con.executemany("insert into w values (?)", [[x] for x in withdrawn])
for t in ("fulltext", "fulltext_nc", "abstracts_nc"):
    check(f"withdrawn PMC articles in {t}", q(f"select count(*) from {T(t)} semi join w using (id)")[0][0])
print("  papers by tier:", q("select source, license_tier, count(*) from p group by all order by all"), flush=True)

print("2. Email addresses", flush=True)
EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"
for t in ("fulltext", "fulltext_nc", "fulltext_arxiv"):
    for col, expr in (("authors", "authors::varchar"), ("abstract", "abstract"), ("body", "body_md")):
        n, ex = q(f"""select count(*), list(m)[:3] from (select regexp_extract({expr}, '{EMAIL}') m from {T(t)}) where m <> ''""")[0]
        masked = [re.sub(r"^[^@]{0,3}[^@]*@", lambda x: x.group(0)[:2] + "…@", e) for e in (ex or [])]
        print(f"  {t}.{col}: {n:,} rows with an address {masked}", flush=True)
        if col == "authors" and n:
            problems.append(f"emails in {t}.authors")
n = q(f"select count(*) from (select regexp_extract(authors::varchar, '{EMAIL}') m from {T('papers')}) where m <> ''")[0][0]
check("papers.authors rows with an address", n)
for t in ("fulltext", "fulltext_nc", "fulltext_arxiv"):
    check(f"{t} rows linking to our image host", q(f"select count(*) from {T(t)} where contains(body_md, 'images.tomesphere.com')")[0][0])

print("3. Loading every config", flush=True)
card = open(f"{dist}/README.md").read()
meta = yaml.safe_load(card.split("---")[1])
for c in meta["configs"]:
    files = sorted(glob.glob(f"{dist}/{c['data_files']}" if isinstance(c["data_files"], str) else f"{dist}/{c['data_files'][0]['path']}"))
    schemas = {str(pq.read_schema(f)) for f in files}
    rows = sum(pq.ParquetFile(f).metadata.num_rows for f in files)
    big = max(os.path.getsize(f) for f in files) / 1e9
    ok = len(files) > 0 and len(schemas) == 1 and big < 20
    print(f"  {'OK ' if ok else 'BAD'} {c['config_name']}: {len(files)} files, {rows:,} rows, largest {big:.2f} GB, {len(schemas)} schema(s)", flush=True)
    if not ok:
        problems.append(f"config {c['config_name']}")
    pq.ParquetFile(files[0]).read_row_group(0)
for f in sorted(glob.glob(f"{dist}/sample/*.parquet")):
    pq.read_table(f)
print(f"  sample: {len(glob.glob(f'{dist}/sample/*.parquet'))} files read", flush=True)

print("4. 20 random papers", flush=True)
# fixed pseudo-random picks per source (arXiv 6, PMC 6, bioRxiv 3, medRxiv 2, eLife 2, F1000Research 1)
ids = [x[0] for x in q(f"""select id from {T('papers')} qualify row_number() over (partition by source order by hash(id || 'check')) <=
                           case source when 'arxiv' then 6 when 'pmc' then 6 when 'biorxiv' then 3 when 'medrxiv' then 2
                                       when 'elife' then 2 else 1 end""")]
for pid in ids:
    src, tier, title = q(f"select source, license_tier, title from {T('papers')} where id = ?".replace("?", f"'{pid}'"))[0]
    has = {t: q(f"select count(*) from {T(t)} where id = '{pid}'")[0][0] for t in ("summaries", "fulltext", "fulltext_nc", "fulltext_arxiv", "vectors_specter2")}
    cites = q(f"select count(*) filter (where citing_id = '{pid}'), count(*) filter (where cited_id = '{pid}') from {T('citations')}")[0]
    expect_ft = {"open": "fulltext", "restricted": "fulltext_nc"}.get(tier) if src != "arxiv" else ("fulltext_arxiv" if tier != "none" else None)
    try:
        req = urllib.request.Request(f"https://tomesphere.com/paper/{urllib.parse.quote(pid, safe='/')}.md", headers={"User-Agent": "tomesphere-release-check"})
        live = urllib.request.urlopen(req, timeout=30).read().decode()
        site = "title matches" if (title or "")[:40].lower() in re.sub(r"\s+", " ", live).lower() else "TITLE DIFFERS"
    except Exception as e:  # noqa: BLE001
        site = f"site error {repr(e)[:40]}"
    ft = "-" if not expect_ft else ("has text" if has[expect_ft] else "no text")
    print(f"  {pid:28} {src:8} {tier:10} summary={has['summaries']} fulltext({expect_ft or 'none'})={ft} "
          f"specter2={has['vectors_specter2']} cites out/in={cites[0]}/{cites[1]} site: {site}", flush=True)
    if any(has[t] for t in ("fulltext", "fulltext_nc", "fulltext_arxiv") if t != expect_ft):
        problems.append(f"{pid} text in the wrong table")

print("5. SHA256SUMS", flush=True)
bad = 0
lines = open(f"{dist}/SHA256SUMS").read().split("\n")
for line in filter(None, lines):
    digest, path = line.split("  ", 1)
    h = hashlib.sha256()
    with open(f"{dist}/{path}", "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 24), b""):
            h.update(chunk)
    bad += h.hexdigest() != digest
listed = {line.split("  ", 1)[1] for line in filter(None, lines)}
unlisted = [os.path.relpath(p, dist) for p in glob.glob(f"{dist}/*/*.parquet") if os.path.relpath(p, dist) not in listed]
check("files whose checksum differs", bad)
check("parquet files missing from SHA256SUMS", len(unlisted))

print("\nPROBLEMS:", problems or "none", flush=True)
