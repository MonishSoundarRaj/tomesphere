"""arXiv records from R2 (content/arxiv/<id>.json, parsed from ar5iv 04.2024 and, for later papers,
arxiv.org/html), read through the temporary reader Worker (reader_worker.js). For every arXiv paper:
the arXiv ids and DOIs found in its parsed reference list -> out/arxiv_refs/part-NNNNN.parquet. For
papers whose license allows it (licenses.py), the full text -> out/fulltext/<tier>/part-arxiv-NNNNN.parquet.
Resumable: ids already in out/arxiv_refs are skipped; ids with no record go to out/arxiv_missing*.txt.
Parsing is CPU-bound, so the ids can be split over n processes (process k of n; own file names each).

    ../sigir2027/bench/.venv/bin/python fetch_arxiv.py out [k n]
"""
import asyncio
import glob
import json
import os
import re
import sys
import zlib

import aiohttp
import orjson
import pyarrow as pa
import pyarrow.parquet as pq

from fetch_fulltext import SCHEMA, SHARD, row
from licenses import from_url, tier

WORKER = "https://YOUR-READER.workers.dev/content/arxiv"
NEW_ID = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?(?![\d])")
# old-style ids are archive/YYMMNNN; a subject class (math.AG, cond-mat.str-el) is not part of the id
OLD_ID = re.compile(r"\b([a-z]+(?:-[a-z]+)*)(?:\.[A-Za-z-]+)?/(\d{7})(?:v\d+)?\b")
DOI = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
REFS_SCHEMA = pa.schema([("id", pa.string()), ("n", pa.int32()), ("arxiv_ids", pa.list_(pa.string())), ("dois", pa.list_(pa.string()))])


def ref_ids(text: str, doi: str | None) -> tuple[list[str], list[str]]:
    t = text or ""
    ax = [m for m in NEW_ID.findall(t) if 1 <= int(m[2:4]) <= 12] + [f"{a}/{num}" for a, num in OLD_ID.findall(t)]
    dois = [d.rstrip(".,;)") for d in DOI.findall(t)] + ([doi] if doi else [])
    return sorted(set(ax)), sorted({d.lower() for d in dois})


async def main(out: str, k: int = 0, nproc: int = 1):
    import duckdb
    papers = duckdb.sql("select id, license_url from 'raw/arxiv_papers.parquet'").fetchall()
    done = set()
    for f in glob.glob(f"{out}/arxiv_refs/part-*.parquet"):
        done.update(pq.read_table(f, columns=["id"])["id"].to_pylist())
    for f in glob.glob(f"{out}/arxiv_missing*.txt"):
        done.update(l.split("\t")[0] for l in open(f))
    todo = [(pid, lic_url) for pid, lic_url in papers if pid not in done and zlib.crc32(pid.encode()) % nproc == k]
    tag = f"p{k}of{nproc}-" if nproc > 1 else ""
    print(f"{len(papers):,} arXiv papers, {len(done):,} done, {len(todo):,} to fetch", flush=True)
    os.makedirs(f"{out}/arxiv_refs", exist_ok=True)
    for t in ("open", "restricted"):
        os.makedirs(f"{out}/fulltext/{t}", exist_ok=True)
    key = open(".reader-key").read().strip()
    refs, full = [], {"open": [], "restricted": []}
    nref = len(glob.glob(f"{out}/arxiv_refs/part-{tag}*.parquet"))
    nfull = {t: len(glob.glob(f"{out}/fulltext/{t}/part-arxiv-{tag}*.parquet")) for t in full}
    missing = open(f"{out}/arxiv_missing{'-' + tag.rstrip('-') if tag else ''}.txt", "a")
    q: asyncio.Queue = asyncio.Queue()
    for item in todo:
        q.put_nowait(item)
    n = 0

    def flush(force=False):
        nonlocal nref, refs
        # refs and full text are flushed together, so a resumed run never skips a paper whose text was lost
        if refs and (force or len(refs) >= SHARD):
            for t in full:
                if full[t]:
                    pq.write_table(pa.Table.from_pylist(full[t], schema=SCHEMA),
                                   f"{out}/fulltext/{t}/part-arxiv-{tag}{nfull[t]:05d}.parquet", compression="zstd")
                    nfull[t] += 1
                    full[t] = []
            pq.write_table(pa.Table.from_pylist(refs, schema=REFS_SCHEMA), f"{out}/arxiv_refs/part-{tag}{nref:05d}.parquet", compression="zstd")
            nref += 1
            refs = []

    async def worker(session):
        nonlocal n
        while not q.empty():
            pid, lic_url = q.get_nowait()
            status = None
            for attempt in range(6):
                try:
                    async with session.get(f"{WORKER}/{pid.replace('/', '_')}.json", headers={"x-build-key": key}) as r:
                        status = r.status
                        if r.status == 200:
                            d = orjson.loads(await r.read())
                            for i, ref in enumerate(d.get("references") or []):
                                if isinstance(ref, dict):
                                    ax, dois = ref_ids(ref.get("text"), ref.get("doi"))
                                    if ax or dois:
                                        refs.append({"id": pid, "n": i, "arxiv_ids": [a for a in ax if a != pid], "dois": dois})
                            lic = from_url(lic_url) or "ARXIV-NONEXCLUSIVE"
                            if tier(lic) != "none":
                                full[tier(lic)].append(row(pid, "arxiv", lic, d))
                            refs.append({"id": pid, "n": -1, "arxiv_ids": [], "dois": []})  # marks the paper as done
                            flush()
                            break
                        if r.status == 404:
                            break
                except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError, ValueError) as e:
                    status = repr(e)[:80]
                await asyncio.sleep(2 * (attempt + 1))
            if status != 200:
                missing.write(f"{pid}\t{status}\n")
            n += 1
            if n % 25_000 == 0:
                missing.flush()
                print(f"{n:,} fetched", flush=True)

    timeout = aiohttp.ClientTimeout(total=120)
    headers = {"User-Agent": "tomesphere-release-build"}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers, connector=aiohttp.TCPConnector(limit=64)) as session:
        await asyncio.gather(*(worker(session) for _ in range(64)))
    flush(force=True)
    missing.close()
    print(f"done: {n:,} this run", flush=True)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], *map(int, sys.argv[2:4])))
