"""Upload the PMC content docs the June ingest never put in R2 (out/fulltext/missing.txt, 1.4M papers;
the site shows only their metadata and summary) from the release's local full text (dist/fulltext),
through the temporary write Worker (pmc_writer_worker.js), which writes only keys that do not exist.
Nothing is fetched from NLM. Docs follow the live content/pmc/*.json fields; the release has no figure
images, so figures keep label and caption and body_md loses its figure image links. Resumable: ids in
logs/pmc_upload_done.txt are skipped. Wrangler OAuth token and build key (.writer-key) never printed.

    ../sigir2027/bench/.venv/bin/python pmc_writer.py deploy
    ../sigir2027/bench/.venv/bin/python pmc_writer.py upload [--limit N] [--ids PMC1,PMC2] [--threads 8]
    ../sigir2027/bench/.venv/bin/python pmc_writer.py delete
"""
import argparse
import gzip
import json
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reader_worker import ACCOUNT, call

NAME = "tome-pmc-writer"
HERE = Path(__file__).parent
API = f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/workers/scripts/{NAME}"
KEYFILE = HERE / ".writer-key"
DONE = HERE / "logs/pmc_upload_done.txt"
BATCH_DOCS, BATCH_BYTES = 40, 3_000_000
IMG = re.compile(r"!\[[^\]]*\]\(figures/[^)]*\)\n?")


def deploy():
    if not KEYFILE.exists():
        KEYFILE.write_text(secrets.token_urlsafe(32))
        KEYFILE.chmod(0o600)
    meta = {"main_module": "pmc_writer_worker.js", "compatibility_date": "2024-11-01",
            "bindings": [{"type": "r2_bucket", "name": "IMAGES", "bucket_name": "tomesphere-images"},
                         {"type": "secret_text", "name": "BUILD_KEY", "text": KEYFILE.read_text().strip()}]}
    b = uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"metadata\"\r\nContent-Type: application/json\r\n\r\n"
            f"{json.dumps(meta)}\r\n--{b}\r\nContent-Disposition: form-data; name=\"pmc_writer_worker.js\"; filename=\"pmc_writer_worker.js\"\r\n"
            f"Content-Type: application/javascript+module\r\n\r\n").encode() + (HERE / "pmc_writer_worker.js").read_bytes() + f"\r\n--{b}--\r\n".encode()
    r = call(API, "PUT", body, f"multipart/form-data; boundary={b}")
    print("upload:", r.get("success"), r.get("errors") or r.get("body", ""))
    r = call(f"{API}/subdomain", "POST", json.dumps({"enabled": True}).encode())
    print("workers.dev:", r.get("success"), r.get("errors") or r.get("body", ""))
    print("url:", url())


def delete():
    r = call(API, "DELETE")
    print("delete:", r.get("success"), r.get("errors") or r.get("body", ""))


def url() -> str:
    sub = call(f"https://api.cloudflare.com/client/v4/accounts/{ACCOUNT}/workers/subdomain", "GET")
    return f"https://{NAME}.{(sub.get('result') or {}).get('subdomain')}.workers.dev"


def doc(r: dict) -> dict:
    body = IMG.sub("", r["body_md"] or "")
    figs = [{"id": f"fig-{i + 1}", "label": f["label"], "caption": f["caption"]} for i, f in enumerate(r["figures"] or [])]
    tabs = [{"id": f"tbl-{i + 1}", "label": t["label"], "caption": t["caption"], "html": t["html"]} for i, t in enumerate(r["tables"] or [])]
    eqs = [{"id": f"eq-{i + 1}", ("mathml" if e.lstrip().startswith("<") else "latex"): e} for i, e in enumerate(x for x in r["equations"] or [] if x)]
    refs = [{"id": f"ref-{i + 1}", "text": x["text"], "doi": x["doi"], "pmid": x["pmid"]} for i, x in enumerate(r["references"] or [])]
    return {"pmcid": r["id"], "source": "pmc", "title": r["title"], "authors": r["authors"] or [], "abstract": r["abstract"],
            "date": r["date"], "journal": r["journal"], "license_url": None, "funding": r["funding"] or [],
            "keywords": r["keywords"] or [], "body_md": body, "figures": figs, "tables": tabs, "equations": eqs,
            "references": refs, "n_figures": len(figs), "n_tables": len(tabs), "n_equations": len(eqs),
            "n_references": len(refs), "body_md_length": len(body)}


def batches(want: set, limit: int | None):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    d = ds.dataset(str(HERE / "dist/fulltext"), format="parquet")
    flt = (pc.field("source") == "pmc") & pc.field("id").isin(sorted(want))
    out, size, n = [], 0, 0
    for rb in d.to_batches(filter=flt, batch_size=2000):
        for r in rb.to_pylist():
            b = json.dumps(doc(r), ensure_ascii=False).encode()
            out.append((f"content/pmc/{r['id']}.json", b))
            size += len(b)
            n += 1
            if len(out) >= BATCH_DOCS or size >= BATCH_BYTES:
                yield out
                out, size = [], 0
            if limit and n >= limit:
                break
        if limit and n >= limit:
            break
    if out:
        yield out


def upload(args):
    key, target = KEYFILE.read_text().strip(), url()
    if args.ids:
        want = set(args.ids.split(","))
    else:
        want = {line.split("\t")[0] for line in open(HERE / "out/fulltext/missing.txt") if line.strip()}
    done = set(DONE.read_text().split()) if DONE.exists() else set()
    want -= done
    print(f"{len(want):,} to upload ({len(done):,} done before)", flush=True)
    lock, tot = threading.Lock(), {"written": 0, "skipped": 0, "bad": 0, "docs": 0, "gz": 0, "fail": 0}
    t0 = time.time()

    def send(batch):
        idx = json.dumps([[k, len(b)] for k, b in batch])
        gz = gzip.compress(b"".join(b for _, b in batch), 6)
        for attempt in range(12):
            try:
                req = urllib.request.Request(target, data=gz, method="POST", headers={
                    "x-build-key": key, "x-index": idx, "Content-Type": "application/octet-stream", "User-Agent": "tome-pmc-writer/1"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    res = json.load(r)
                break
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError) as e:
                if attempt == 11:
                    with lock:
                        tot["fail"] += len(batch)
                    print(f"gave up on a batch ({batch[0][0]}): {e}", flush=True)
                    return
                time.sleep(min(300, 5 * 2 ** attempt))
        with lock:
            for k in ("written", "skipped", "bad"):
                tot[k] += res[k]
            tot["docs"] += len(batch)
            tot["gz"] += len(gz)
            if res["bad"] == 0:
                with open(DONE, "a") as f:
                    f.write("".join(k.split("/")[-1][:-5] + "\n" for k, _ in batch))
            if tot["docs"] % 4000 < len(batch):
                dt = time.time() - t0
                print(f"{time.strftime('%H:%M:%S')} {tot['docs']:,} docs ({tot['docs'] / dt:.0f}/s, {tot['gz'] / dt / 1e6:.1f} MB/s gz) "
                      f"written {tot['written']:,} skipped {tot['skipped']:,} bad {tot['bad']} failed {tot['fail']}", flush=True)

    with ThreadPoolExecutor(args.threads) as ex:
        sem = threading.Semaphore(args.threads * 2)
        for batch in batches(want, args.limit):
            sem.acquire()
            ex.submit(send, batch).add_done_callback(lambda _: sem.release())
    print(f"done: {json.dumps(tot)} in {time.time() - t0:.0f} s", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["deploy", "delete", "upload"])
    p.add_argument("--limit", type=int)
    p.add_argument("--ids")
    p.add_argument("--threads", type=int, default=8)
    a = p.parse_args()
    upload(a) if a.cmd == "upload" else {"deploy": deploy, "delete": delete}[a.cmd]()
