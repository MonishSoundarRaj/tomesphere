"""Embed every paper's title + abstract with bge-m3 on Workers AI, for re-scoring search
candidates (search_rerank_eval.py: BM25 + dense). Writes float16 unit vectors in the order of
data/lookup.sqlite rowids, plus the ids, and resumes from where it stopped.

    .venv/bin/python embed_all.py data/lookup.sqlite data/m3      # -> m3/vectors.f16, m3/ids.txt
"""
import os
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import numpy as np

AI = "http://127.0.0.1:7901/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/run/@cf/baai/bge-m3"
DIM, BATCH = 1024, 50
WORKERS = int(os.environ.get("WORKERS", 8))
client = httpx.Client(timeout=180, limits=httpx.Limits(max_connections=WORKERS))


def embed(texts: list[str]) -> np.ndarray:
    for attempt in range(12):
        try:
            r = client.post(AI, json={"text": texts})
            if r.status_code == 200:
                v = np.asarray(r.json()["result"]["data"], dtype=np.float32)
                return (v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)).astype(np.float16)
        except httpx.HTTPError:
            pass
        time.sleep(min(60, 2 * (attempt + 1)))
    raise RuntimeError("bge-m3 kept failing")


def main(db_path: str, out: str):
    os.makedirs(out, exist_ok=True)
    db = sqlite3.connect(db_path)
    n = db.execute("select max(rowid) from papers").fetchone()[0]
    vec = np.lib.format.open_memmap(f"{out}/vectors.npy", mode="r+" if os.path.exists(f"{out}/vectors.npy") else "w+",
                                    dtype=np.float16, shape=(n, DIM))
    done_path = f"{out}/done.txt"  # first rowid of every finished block
    done = set(int(x) for x in open(done_path).read().split()) if os.path.exists(done_path) else set()
    lock = threading.Lock()
    blocks = [s for s in range(1, n + 1, BATCH) if s not in done]
    print(f"{n:,} papers, {len(done) * BATCH:,} done, {len(blocks):,} blocks to go", flush=True)
    t0, count = time.time(), [0]

    def work(start: int):
        with lock:
            rows = sqlite3.connect(db_path).execute(
                "select rowid, title, abstract from papers where rowid between ? and ? order by rowid",
                (start, start + BATCH - 1)).fetchall()
        if not rows:
            return
        v = embed([f"{t}. {a}"[:1500] for _, t, a in rows])
        with lock:
            for (rowid, _, _), x in zip(rows, v):
                vec[rowid - 1] = x
            with open(done_path, "a") as f:
                f.write(f"{start}\n")
            count[0] += len(rows)
            if count[0] % 50_000 < BATCH:
                rate = count[0] / (time.time() - t0)
                print(f"{count[0]:,} embedded, {rate:.0f}/s, ~{(n - len(done) * BATCH - count[0]) / rate / 3600:.1f} h left",
                      flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        list(ex.map(work, blocks))
    vec.flush()
    ids = [""] * n  # line i is the paper at vector row i (empty where a rowid was replaced)
    for rowid, pid in db.execute("select rowid, id from papers"):
        ids[rowid - 1] = pid
    with open(f"{out}/ids.txt", "w") as f:
        f.write("\n".join(ids) + "\n")
    print("done", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
