"""Reruns Europe PMC questions whose tool calls ran while the laptop was not fully awake. A search sent before the lid
closed can come back after wake (or in a few-second maintenance wake with no network) as "No papers found", which the
agent takes as a real answer (seen 2026-11-24, 15:13-21:52). The local back ends are not affected: their servers sleep
with the agent, and a failed model call is retried by inspect, so only the Europe PMC + OpenAlex lanes are checked.

Awake periods come from the macOS power log: from 45 s after each full wake (time for wifi to rejoin) to the next sleep.
A wake with no network (2026-11-26, 08:07 until the hotspot came on) does not show there, so a question that had a model
call fail to connect also counts. A short internet outage while awake does not fail the model calls (they wait), so
tomebench/net_watch.sh logs outages (logs/console/net_watch.txt), and a tool call that overlaps one, or 45 s after it,
counts too if it came back empty ("No papers found", "No open-access full text", ...): one that came back with results
got them after the server's retries, and outages every 20-60 min (2026-11-26) would otherwise flag most registry
questions in every rerun. For each Europe PMC run that the job queue has finished, the questions whose kept answer (newest log first,
as report.best_log) made such a tool call or lost the network are rerun into the same log directory, one run at a time,
until none are left. Reruns are recorded in logs/tb/sleep_reruns.jsonl.

    .venv/bin/python -u tomebench/sleep_rerun.py [--dry-run] >> logs/console/tb_sleep_rerun.txt 2>&1
"""
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inspect_ai.log import read_eval_log  # noqa: E402

import jobqueue as q  # noqa: E402

RECORD = f"{q.BENCH}/logs/tb/sleep_reruns.jsonl"
WIFI = dt.timedelta(seconds=45)
NET = f"{q.BENCH}/logs/console/net_watch.txt"
# Before net_watch.sh ran: in the live sample buffer, no call finished from 12:19:42 to 12:22:27, a model call waited
# through it, and the searches that spanned it came back empty after 95-167 s.
KNOWN_OUTAGES = [("2026-11-26T12:19:40-0500", "2026-11-26T12:22:30-0500")]
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}) (Sleep|Wake)\s+\t(Entering Sleep|Wake from)")


def awake_periods() -> list[tuple[dt.datetime, dt.datetime]]:
    """(from, to) of each full-wake period in the power log; the last one is open-ended."""
    periods, start = [], dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    for line in subprocess.run(["pmset", "-g", "log"], capture_output=True, text=True).stdout.splitlines():
        m = LINE.match(line)
        if not m:
            continue
        t = dt.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S %z")
        if m.group(2) == "Sleep" and start is not None:
            periods.append((start, t))
            start = None
        elif m.group(2) == "Wake" and start is None:
            start = t + WIFI
    if start is not None:
        periods.append((start, dt.datetime.max.replace(tzinfo=dt.timezone.utc)))
    return periods


def outages() -> list[tuple[dt.datetime, dt.datetime]]:
    """(from, to) of each internet outage, known or logged by net_watch.sh, to 45 s after it ended."""
    spans, down = [(dt.datetime.fromisoformat(a), dt.datetime.fromisoformat(b)) for a, b in KNOWN_OUTAGES], None
    for line in open(NET) if os.path.exists(NET) else []:
        t, state = line.split()[:2]
        if state == "down":
            down = down or dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%S%z")
        elif state == "up" and down:
            spans.append((down, dt.datetime.strptime(t, "%Y-%m-%dT%H:%M:%S%z")))
            down = None
    if down:
        spans.append((down, dt.datetime.max.replace(tzinfo=dt.timezone.utc) - WIFI))
    return [(a, b + WIFI) for a, b in spans]


def affected(lane: str, fam: str, periods, gaps) -> list[str]:
    """Questions whose kept answer made a tool call outside the awake periods or got an empty result during an outage,
    or had a model call fail to connect."""
    kept = {}
    for p in sorted(glob.glob(f"{q.BENCH}/logs/tb/{lane}/*_{fam}_*.eval"), reverse=True):
        for x in read_eval_log(p).samples or []:
            if x.id not in kept or (kept[x.id].error and not x.error):
                kept[x.id] = x
    out = []
    for qid, x in kept.items():
        for e in x.events:
            end = getattr(e, "completed", None) or e.timestamp
            if (e.event == "tool" and (not any(a <= e.timestamp and end <= b for a, b in periods)
                                       or str(e.result).startswith("No ")
                                       and any(e.timestamp < b and a < end for a, b in gaps))
                    or e.event == "model" and e.error and "connect" in str(e.error).lower()):
                out.append(qid)
                break
    return sorted(out)


def rerun(job, ids):
    lane, model, fam, args = job
    args = [a for i, a in enumerate(args) if a != "--sample-id" and (i == 0 or args[i - 1] != "--sample-id")]
    solver = "read_qa" if fam == "read" else "find_all"
    with open(f"{q.BENCH}/logs/console/tb_{lane}.txt", "a") as con:
        con.write(f"== {time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} sleep rerun {lane} {fam} {len(ids)} questions\n")
        con.flush()
        return subprocess.run(["./run_eval.sh", model, f"tomebench/tasks.py@{fam}", f"tomebench/agent.py@{solver}",
                               f"logs/tb/{lane}", *args, "--sample-id", ",".join(ids), "--max-samples", "4"],
                              cwd=q.BENCH, stdout=con, stderr=subprocess.STDOUT).returncode


def main(dry_run: bool):
    jobs = [j for j in q.JOBS if "_open" in j[0]]
    tries: dict[tuple[str, str], int] = {}
    while True:
        busy = {(lane, fam) for lane, fam, _ in q.running()}
        waiting = 0
        for job in jobs:
            key = job[0], job[2]
            if tries.get(key, 0) >= 3:
                continue
            if key in busy or q.state(*key)[0] != "done":
                waiting += 1
                continue
            ids = affected(*key, awake_periods(), outages())
            if not ids:
                tries[key] = 3
                continue
            print(time.strftime("%H:%M:%S"), "rerun", *key, len(ids), ",".join(ids), flush=True)
            if dry_run:
                tries[key] = 3
                continue
            code = rerun(job, ids)
            tries[key] = tries.get(key, 0) + 1  # checked again next round; clean then, or rerun up to 3 times
            with open(RECORD, "a") as f:
                f.write(json.dumps({"lane": key[0], "task": key[1], "ids": ids, "exit": code,
                                    "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
        if dry_run or not waiting and all(tries.get((j[0], j[2]), 0) >= 3 for j in jobs):
            print(time.strftime("%H:%M:%S"), "done", flush=True)
            return
        time.sleep(300)


if __name__ == "__main__":
    main("--dry-run" in sys.argv)
