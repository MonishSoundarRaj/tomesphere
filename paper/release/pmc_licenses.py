"""Per-article license for every PMC paper in the snapshot, from NLM's PMC Article Datasets on AWS
(public bucket pmc-oa-opendata, anonymous HTTPS; no account or cost).

1. The bucket inventory (raw/pmc/manifest.json, 2026-11-20) lists every metadata/PMCxxx.N.json key.
2. For each snapshot PMCID take the latest version and fetch its metadata JSON: license_code,
   is_pmc_openaccess, is_manuscript, is_retracted, pmid, doi.
3. PMCIDs with no version in the bucket are written with status "not_in_bucket" (articles NLM no
   longer distributes, such as the COVID-era withdrawals).

Resumable: ids already fetched are skipped; failed ones are retried, and readers keep the last
record per id.

    ../sigir2027/bench/.venv/bin/python pmc_licenses.py raw/pmc/licenses.jsonl
"""
import asyncio
import csv
import gzip
import io
import json
import re
import sys
import urllib.request

import aiohttp
import pyarrow.parquet as pq

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com/"
KEEP = ("pmcid", "version", "pmid", "doi", "license_code", "is_pmc_openaccess", "is_manuscript",
        "is_retracted", "is_historical_ocr")


def latest_versions() -> dict[str, int]:
    manifest = json.load(open("raw/pmc/manifest.json"))
    latest = {}
    for f in manifest["files"]:
        data = urllib.request.urlopen(BUCKET + f["key"], timeout=300).read()
        for row in csv.reader(io.TextIOWrapper(gzip.GzipFile(fileobj=io.BytesIO(data)), encoding="utf-8")):
            m = re.match(r"metadata/(PMC\d+)\.(\d+)\.json$", row[1])
            if m and int(m[2]) > latest.get(m[1], 0):
                latest[m[1]] = int(m[2])
        print(f"inventory: {len(latest):,} PMCIDs so far", flush=True)
    return latest


async def main(out: str):
    t = pq.read_table("raw/bio_papers_load.parquet", columns=["id", "source"])
    ids = [i for i, s in zip(t["id"].to_pylist(), t["source"].to_pylist()) if s == "pmc"]
    done = set()
    try:
        done = {r["id"] for r in map(json.loads, open(out)) if r["status"] in ("ok", "not_in_bucket", "http_404")}
    except FileNotFoundError:
        pass
    latest = latest_versions()
    todo = [i for i in ids if i not in done]
    print(f"{len(ids):,} PMC papers in the snapshot, {len(done):,} done, {len(todo):,} to fetch", flush=True)
    fh = open(out, "a")
    q: asyncio.Queue = asyncio.Queue()
    for i in todo:
        q.put_nowait(i)
    n = 0

    async def worker(session):
        nonlocal n
        while not q.empty():
            pid = q.get_nowait()
            v = latest.get(pid)
            rec = {"id": pid, "status": "not_in_bucket"}
            if v:
                for attempt in range(6):
                    try:
                        async with session.get(f"{BUCKET}metadata/{pid}.{v}.json") as r:
                            if r.status == 200:
                                j = await r.json(content_type=None)
                                rec = {"id": pid, "status": "ok", **{k: j.get(k) for k in KEEP}}
                                break
                            rec = {"id": pid, "status": f"http_{r.status}"}
                            if r.status < 500 and r.status != 429:
                                break
                    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                        rec = {"id": pid, "status": "error", "error": repr(e)[:200]}
                    await asyncio.sleep(2 * (attempt + 1))
            fh.write(json.dumps(rec) + "\n")
            n += 1
            if n % 50_000 == 0:
                fh.flush()
                print(f"{n:,} fetched", flush=True)

    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(limit=128)) as session:
        await asyncio.gather(*(worker(session) for _ in range(128)))
    fh.close()
    print(f"done: {n:,} fetched this run", flush=True)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
