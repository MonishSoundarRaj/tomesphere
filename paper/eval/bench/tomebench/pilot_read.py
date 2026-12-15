"""Pilot of gen_read.py on a few candidates: prints each draft's status and question (no files written)."""
import json
import sys
import time

import gen_read

gen_read.POOL = {"bio": int(sys.argv[1]), "arxiv": int(sys.argv[2])}
t = time.time()
cands = gen_read.candidates(gen_read.connect())
print(f"candidates in {time.time() - t:.0f}s", flush=True)
for c in cands:
    t = time.time()
    r = gen_read.make(c)
    print(f"\n[{r['domain']} {r['paper']}] {r['status']} {r.get('why', '')} ({time.time() - t:.0f}s)")
    if r["status"] == "ok":
        print(json.dumps({k: r[k] for k in ("question", "options", "target", "evidence", "abstract_check")}, indent=1, ensure_ascii=False))
