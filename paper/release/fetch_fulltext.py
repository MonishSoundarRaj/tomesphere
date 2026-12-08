"""Full text of the papers whose license allows redistribution, read from the parsed JSON records in
R2 (public images.tomesphere.com/content/..., the same files the site serves) and written as Parquet
shards of 50,000 papers: out/fulltext/<tier>/part-NNNNN.parquet, tier "open" or "restricted" (see
licenses.py). Email addresses are replaced in every text field. Resumable: ids already in a shard are
skipped; ids that return no record are listed in out/fulltext/missing.txt.

    ../sigir2027/bench/.venv/bin/python fetch_fulltext.py out/fulltext_want.parquet out/fulltext
"""
import asyncio
import glob
import json
import os
import re
import sys

import aiohttp
import pyarrow as pa
import pyarrow.parquet as pq

BASE = "https://images.tomesphere.com/content"
SHARD = 50_000
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SCHEMA = pa.schema([
    ("id", pa.string()), ("source", pa.string()), ("license", pa.string()),
    ("title", pa.string()), ("abstract", pa.string()), ("body_md", pa.string()),
    ("authors", pa.list_(pa.struct([("name", pa.string()), ("orcid", pa.string()), ("affiliations", pa.list_(pa.string()))]))),
    ("journal", pa.string()), ("date", pa.string()), ("keywords", pa.list_(pa.string())), ("funding", pa.list_(pa.string())),
    ("tables", pa.list_(pa.struct([("label", pa.string()), ("caption", pa.string()), ("html", pa.string())]))),
    ("figures", pa.list_(pa.struct([("label", pa.string()), ("caption", pa.string())]))),
    ("equations", pa.list_(pa.string())),
    ("references", pa.list_(pa.struct([("text", pa.string()), ("doi", pa.string()), ("pmid", pa.string())]))),
])


def url(pid: str, source: str) -> str:
    if source == "pmc":
        return f"{BASE}/pmc/{pid}.json"
    if source in ("biorxiv", "medrxiv"):
        return f"{BASE}/{source}/{pid}.json"
    return f"{BASE}/{source}/{pid.replace('/', '_')}.json"


def scrub(v):
    if isinstance(v, str):
        return EMAIL.sub("[email removed]", v)
    if isinstance(v, list):
        return [scrub(x) for x in v]
    if isinstance(v, dict):
        return {k: scrub(x) for k, x in v.items()}
    return v


def row(pid: str, source: str, lic: str, d: dict) -> dict:
    d = scrub(d)
    s = lambda x: None if x is None else str(x)
    return {
        "id": pid, "source": source, "license": lic,
        "title": d.get("title"), "abstract": d.get("abstract"), "body_md": d.get("body_md"),
        "authors": [{"name": s(a.get("name")), "orcid": s(a.get("orcid")),
                     "affiliations": [s(x) for x in (a.get("affiliations") or [])]} if isinstance(a, dict)
                    else {"name": s(a), "orcid": None, "affiliations": []} for a in (d.get("authors") or [])],
        "journal": s(d.get("journal")), "date": s(d.get("date")),
        "keywords": [s(x) for x in (d.get("keywords") or [])], "funding": [s(x) for x in (d.get("funding") or [])],
        "tables": [{"label": s(t.get("label")), "caption": s(t.get("caption")), "html": s(t.get("html"))} for t in (d.get("tables") or []) if isinstance(t, dict)],
        "figures": [{"label": s(f.get("label")), "caption": s(f.get("caption"))} for f in (d.get("figures") or []) if isinstance(f, dict)],
        "equations": [s(e.get("latex") if isinstance(e, dict) else e) for e in (d.get("equations") or [])],
        "references": [{"text": s(r.get("text")), "doi": s(r.get("doi")), "pmid": s(r.get("pmid"))} for r in (d.get("references") or []) if isinstance(r, dict)],
    }


async def main(want_path: str, out_dir: str):
    want = pq.read_table(want_path).to_pylist()
    done = set()
    for f in glob.glob(f"{out_dir}/*/part-*.parquet"):
        done.update(pq.read_table(f, columns=["id"])["id"].to_pylist())
    missing_path = f"{out_dir}/missing.txt"
    if os.path.exists(missing_path):
        done.update(l.split("\t")[0] for l in open(missing_path))
    todo = [w for w in want if w["id"] not in done]
    print(f"{len(want):,} wanted, {len(done):,} done, {len(todo):,} to fetch", flush=True)
    for tier in ("open", "restricted"):
        os.makedirs(f"{out_dir}/{tier}", exist_ok=True)
    buffers = {"open": [], "restricted": []}
    shard_no = {t: len(glob.glob(f"{out_dir}/{t}/part-*.parquet")) for t in buffers}
    missing = open(missing_path, "a")
    q: asyncio.Queue = asyncio.Queue()
    for w in todo:
        q.put_nowait(w)
    n = 0

    def flush(tier: str, force: bool = False):
        if buffers[tier] and (force or len(buffers[tier]) >= SHARD):
            pq.write_table(pa.Table.from_pylist(buffers[tier], schema=SCHEMA),
                           f"{out_dir}/{tier}/part-{shard_no[tier]:05d}.parquet", compression="zstd")
            shard_no[tier] += 1
            buffers[tier] = []

    async def worker(session):
        nonlocal n
        while not q.empty():
            w = q.get_nowait()
            status = None
            for attempt in range(6):
                try:
                    async with session.get(url(w["id"], w["source"])) as r:
                        status = r.status
                        if r.status == 200:
                            d = await r.json(content_type=None)
                            buffers[w["tier"]].append(row(w["id"], w["source"], w["license"], d))
                            flush(w["tier"])
                            break
                        if r.status == 404:
                            break
                except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError, ValueError) as e:
                    status = repr(e)[:80]
                await asyncio.sleep(2 * (attempt + 1))
            if status != 200:
                missing.write(f"{w['id']}\t{status}\n")
            n += 1
            if n % 25_000 == 0:
                missing.flush()
                print(f"{n:,} fetched", flush=True)

    timeout = aiohttp.ClientTimeout(total=120)
    headers = {"User-Agent": "tomesphere-release-build"}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers, connector=aiohttp.TCPConnector(limit=64)) as session:
        await asyncio.gather(*(worker(session) for _ in range(64)))
    for tier in buffers:
        flush(tier, force=True)
    missing.close()
    print(f"done: {n:,} this run", flush=True)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1], sys.argv[2]))
