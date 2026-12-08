"""Speed and memory of each tool set with nothing else queued (written 2026-11-27). tool_latency.py reads the times the
agents saw, but up to 3 runs shared each server then, and the Europe PMC + OpenAlex server holds one arXiv request
every 3 s for all of them, so its times there are mostly queueing. Here the tool calls of 25 sampled questions per tool
set (real agent calls from the kept logs, in their order, with the question's date window) are replayed one at a time.

  title/abstract, full text   a fresh offline server on its own port: start-up time, then peak resident memory over
                              the replay (the snapshot's files may already be in the OS cache from the bench servers)
  Europe PMC + OpenAlex       the running bench wrappers (:7916 find, :7917 with citation tools), so the times include
                              the public APIs and their rate limits

Also the snapshot's disk sizes. Writes logs/diag/tool_probe.txt; arguments pick tool sets by their first word.

    .venv/bin/python -u tomebench/tool_probe.py | tee logs/diag/tool_probe.txt
    .venv/bin/python -u tomebench/tool_probe.py Europe | tee -a logs/diag/tool_probe.txt
"""
import os
import random
import subprocess
import sys
import threading
import time

import httpx
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import BENCH, best_log  # noqa: E402

REL = os.path.abspath(os.path.join(BENCH, "../../release"))
MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
N_Q = 25
SETS = {"title/abstract": ({"registry": "off", "cite": "off", "read": "off"}, {}),
        "full text": ({"registry": "fta", "cite": "fta", "read": "fta"},
                      {"TOME_EXTRA": "fulltext", "FT_INDEX": os.path.join(REL, "offline_index", "bm25_fulltext")}),
        "Europe PMC + OpenAlex": ({"registry": "open", "cite": "openc", "read": "openc"}, None)}
OPEN_URL = {"open": "http://127.0.0.1:7916", "openc": "http://127.0.0.1:7917"}
LOCAL = {"submit", "find_in_text"}  # answered inside the agent harness, not by a server


def sample_questions(lanes: dict, rng: random.Random) -> list:
    """(lane, date window, [(tool, arguments)]) for N_Q questions drawn from all models' kept logs."""
    pool = []
    for task, b in lanes.items():
        for m in MODELS:
            log = best_log(f"{m}_{b}", task)
            for x in log.samples if log else []:
                calls = [(e.function, dict(e.arguments or {})) for e in x.events if e.event == "tool"]
                if any(f not in LOCAL for f, _ in calls):
                    md = x.metadata or {}
                    pool.append((b, md.get("start", "2026-01-01"), md.get("end", "2026-05-31"), calls))
    return rng.sample(pool, N_Q)


def replay(url: str, qs: list, names: set) -> tuple[list, list, dict]:
    per_call, per_q, by_fn = [], [], {}
    with httpx.Client(timeout=600) as c:
        for lane, lo, hi, calls in qs:
            u = url or OPEN_URL[lane]
            tq = 0.0
            for fn, args in calls:
                if fn not in names:
                    continue
                if fn == "search_papers":
                    args = {**args, "date_min": max(args.get("date_min") or lo, lo), "date_max": min(args.get("date_max") or hi, hi)}
                t = time.perf_counter()
                c.post(f"{u}/call", json={"name": fn, "arguments": args})
                dt = time.perf_counter() - t
                per_call.append(dt)
                by_fn.setdefault(fn, []).append(dt)
                tq += dt
            per_q.append(tq)
    return per_call, per_q, by_fn


def rss_gb(pid: int) -> float:
    out = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return int(out) / 1e6 if out else 0.0


def fresh_server(env: dict, port: int):
    t0 = time.perf_counter()
    p = subprocess.Popen([sys.executable, "-u", os.path.join(BENCH, "tomebench", "offline_toolserver.py")],
                         env={**os.environ, **env, "OFFLINE_PORT": str(port)}, cwd=BENCH,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    while True:
        try:
            specs = httpx.get(f"http://127.0.0.1:{port}/tools", timeout=5).json()
            return p, time.perf_counter() - t0, {s["name"] for s in specs}
        except httpx.HTTPError:
            if p.poll() is not None:
                raise RuntimeError(f"server on :{port} exited")
            time.sleep(0.2)


def pct(v: list, q: float) -> float:
    return float(np.percentile(v, q)) if v else float("nan")


def du(path: str) -> float:
    if os.path.isfile(path):
        return os.path.getsize(path) / 1e9
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(path) for f in fs) / 1e9


def main():
    rng = random.Random(0)
    print(f"load average at start: {os.getloadavg()[0]:.1f}")
    for port, (name, (lanes, env)) in enumerate(SETS.items(), start=7920):
        qs = sample_questions(lanes, rng)
        if sys.argv[1:] and name.split()[0].split("/")[0] not in sys.argv[1:]:
            continue
        peak, stop = [0.0], threading.Event()
        if env is None:
            names = {s["name"] for u in OPEN_URL.values() for s in httpx.get(f"{u}/tools", timeout=30).json()}
            per_call, per_q, by_fn = replay("", qs, names)
            head = f"{name} (running wrappers)"
        else:
            p, start, names = fresh_server(env, port)
            idle = rss_gb(p.pid)

            def watch():
                while not stop.is_set():
                    peak[0] = max(peak[0], rss_gb(p.pid))
                    time.sleep(0.2)
            th = threading.Thread(target=watch, daemon=True)
            th.start()
            try:
                per_call, per_q, by_fn = replay(f"http://127.0.0.1:{port}", qs, names)
            finally:
                stop.set()
                th.join()
                p.terminate()
                p.wait()
            head = f"{name} (fresh server): start-up {start:.1f}s, resident {idle:.2f} GB idle, {peak[0]:.2f} GB peak"
        print(f"\n{head}\n  {len(per_call)} calls from {len(qs)} questions; per call median {pct(per_call, 50):.2f}s "
              f"p90 {pct(per_call, 90):.2f}s; tool time per question median {pct(per_q, 50):.1f}s p90 {pct(per_q, 90):.1f}s")
        for fn in sorted(by_fn, key=lambda f: -len(by_fn[f])):
            v = by_fn[fn]
            print(f"  {fn:16}{len(v):>6}  median {pct(v, 50):6.2f}s  p90 {pct(v, 90):6.2f}s", flush=True)
    print("\ndisk (GB)")
    for rel in ("dist", "offline_index/bm25", "offline_index/bm25_fulltext", "offline_index/specter2.f16",
                "offline_index/specter2_ids.parquet"):
        path = os.path.join(REL, rel)
        if os.path.exists(path):
            print(f"  {rel:36}{du(path):8.1f}")


if __name__ == "__main__":
    main()
