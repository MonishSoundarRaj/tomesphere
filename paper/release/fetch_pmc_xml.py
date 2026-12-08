"""Fills the PMC papers that have no parsed record in R2 (about 30%; the June ingest never uploaded
them, so the site shows only their metadata and summary). For each one in out/fulltext/missing.txt,
fetch the JATS XML of its latest version from NLM's public PMC Article Datasets bucket and parse it
with our own parser (pipeline-scripts/parsers/jats-to-content.py), so the rows match the others.
Writes out/fulltext/<tier>/part-nlm-NNNNN.parquet. Resumable: ids in those shards are skipped;
failures go to out/fulltext/missing_nlm.txt.

    ../sigir2027/bench/.venv/bin/python fetch_pmc_xml.py out/fulltext_want_pmc.parquet out/fulltext
"""
import glob
import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.request
from multiprocessing import Pool

import pyarrow as pa
import pyarrow.parquet as pq

from fetch_fulltext import SCHEMA, row

SHARD = 10_000

BUCKET = "https://pmc-oa-opendata.s3.amazonaws.com"
_spec = importlib.util.spec_from_file_location("jats", os.path.join(os.path.dirname(__file__), "../../pipeline-scripts/parsers/jats-to-content.py"))
jats = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(jats)


def one(job):
    pid, version, source, lic, tier = job
    url = f"{BUCKET}/{pid}.{version}/{pid}.{version}.xml"
    for attempt in range(5):
        try:
            xml = urllib.request.urlopen(url, timeout=120).read()
            break
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return tier, None, f"{pid}\thttp_404"
            err = f"http_{e.code}"
        except Exception as e:  # noqa: BLE001
            err = repr(e)[:80]
        time.sleep(3 * (attempt + 1))
    else:
        return tier, None, f"{pid}\t{err}"
    # NLM's current XML names the PMC ID "pmcid"; the parser (written for the older dump) wants "pmc"
    # and drops papers that have neither that nor a DOI. Parse errors are not retried.
    try:
        d = jats.parse_jats(xml.replace(b'pub-id-type="pmcid"', b'pub-id-type="pmc"'), "pmc")
    except Exception as e:  # noqa: BLE001
        return tier, None, f"{pid}\tparse_{repr(e)[:70]}"
    if d is None:
        return tier, None, f"{pid}\tparse_none"
    return tier, row(pid, source, lic, d), None


def main(want_path: str, out_dir: str):
    missing = {l.split("\t")[0] for l in open(f"{out_dir}/missing.txt")}
    versions = {}
    for r in map(json.loads, open("raw/pmc/licenses.jsonl")):
        if r.get("status") == "ok":
            versions[r["id"]] = r["version"]
    done = set()
    for f in glob.glob(f"{out_dir}/*/part-nlm-*.parquet"):
        done.update(pq.read_table(f, columns=["id"])["id"].to_pylist())
    if os.path.exists(f"{out_dir}/missing_nlm.txt"):
        done.update(l.split("\t")[0] for l in open(f"{out_dir}/missing_nlm.txt"))
    jobs = [(w["id"], versions[w["id"]], w["source"], w["license"], w["tier"])
            for w in pq.read_table(want_path).to_pylist()
            if w["id"] in missing and w["id"] in versions and w["id"] not in done]
    print(f"{len(missing):,} without an R2 record, {len(done):,} done, {len(jobs):,} to fetch from NLM", flush=True)
    buffers = {"open": [], "restricted": []}
    shard_no = {t: len(glob.glob(f"{out_dir}/{t}/part-nlm-*.parquet")) for t in buffers}
    failed = open(f"{out_dir}/missing_nlm.txt", "a")

    def flush(tier, force=False):
        if buffers[tier] and (force or len(buffers[tier]) >= SHARD):
            pq.write_table(pa.Table.from_pylist(buffers[tier], schema=SCHEMA),
                           f"{out_dir}/{tier}/part-nlm-{shard_no[tier]:05d}.parquet", compression="zstd")
            shard_no[tier] += 1
            buffers[tier] = []

    with Pool(96) as pool:
        for n, (tier, rec, err) in enumerate(pool.imap_unordered(one, jobs, chunksize=16), 1):
            if rec:
                buffers[tier].append(rec)
                flush(tier)
            else:
                failed.write(err + "\n")
            if n % 10_000 == 0:
                failed.flush()
                print(f"{n:,} done", flush=True)
    for t in buffers:
        flush(t, force=True)
    failed.close()
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
