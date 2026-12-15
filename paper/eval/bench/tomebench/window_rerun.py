"""Reruns the Europe PMC questions that searched outside the question's window (found 2026-11-26).

The harness clamps an agent's search dates to the window (tome_agent.py), so an agent that asks for an earlier year
sends an empty range, e.g. 2026-01-01 to 2024-12-31. The snapshot servers answer that with no papers; Europe PMC ignored
it and searched all dates, so on cite questions an agent could look up the older cited papers there and not with our
tools. open_toolserver.py now answers such a range with no papers. This finds every question whose kept answer has a
search that sent an empty range and got papers back, and reruns those questions into the same log directory on fixed
servers (report.best_log keeps the newest answer).

    .venv/bin/python -u tomebench/window_rerun.py --list                     # affected questions per lane
    OPEN_TOOLS=http://127.0.0.1:7916 OPEN_CIT_TOOLS=http://127.0.0.1:7917 \
        .venv/bin/python -u tomebench/window_rerun.py go_openc:cite ds_open:registry ...
"""
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jobqueue as q  # noqa: E402
from report import DATA, best_log  # noqa: E402

WINDOWS = {r["id"]: r["window"] for f in ("registry", "cite", "read") for line in open(f"{DATA}/{f}.jsonl")
           for r in [json.loads(line)]}


def empty_range_hits(sample) -> bool:
    """A search whose dates, clamped to the window as tome_agent.py does, form an empty range, and that returned papers."""
    lo, hi = WINDOWS[sample.id]
    for e in sample.events:
        if e.event != "tool" or e.function != "search_papers":
            continue
        a = e.arguments or {}
        dmin = max(a["date_min"], lo) if isinstance(a.get("date_min"), str) and a["date_min"] else lo
        dmax = min(a["date_max"], hi) if isinstance(a.get("date_max"), str) and a["date_max"] else hi
        if dmin > dmax and str(e.result).startswith("Top "):
            return True
    return False


def affected(lane: str, fam: str) -> list[str]:
    log = best_log(lane, fam)
    return sorted(s.id for s in log.samples if s.id in WINDOWS and empty_range_hits(s)) if log else []


def lanes() -> list[tuple[str, str]]:
    return [(j[0], j[2]) for j in q.JOBS if "_open" in j[0]] + [("so_open", "registry"), ("so_openc", "cite"),
                                                                 ("so_openc", "read")]


def main(args: list[str]):
    if args == ["--list"]:
        for lane, fam in lanes():
            print(f"{lane:10} {fam:9} {len(affected(lane, fam)):>4}", flush=True)
        return
    for lane, fam in [tuple(a.split(":")) for a in args]:
        ids = affected(lane, fam)
        if not ids:  # an empty --sample-id would run every question
            print(time.strftime("%H:%M:%S"), "nothing to rerun", lane, fam, flush=True)
            continue
        job = next(j for j in q.JOBS if j[0] == lane and j[2] == fam)
        rest = [a for i, a in enumerate(job[3]) if a != "--sample-id" and (i == 0 or job[3][i - 1] != "--sample-id")]
        print(time.strftime("%H:%M:%S"), "window rerun", lane, fam, len(ids), flush=True)
        with open(f"{q.BENCH}/logs/console/tb_{lane}.txt", "a") as con:
            con.write(f"== {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} rerun of {len(ids)} questions whose "
                      f"Europe PMC search returned papers for an empty date range (window_rerun.py)\n")
            con.flush()
            code = subprocess.run(["./run_eval.sh", job[1], f"tomebench/tasks.py@{fam}",
                                   f"tomebench/agent.py@{'read_qa' if fam == 'read' else 'find_all'}", f"logs/tb/{lane}",
                                   *rest, "--sample-id", ",".join(ids), "--max-samples", "4"],
                                  cwd=q.BENCH, stdout=con, stderr=subprocess.STDOUT).returncode
        print(time.strftime("%H:%M:%S"), "exit", lane, fam, code, flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
