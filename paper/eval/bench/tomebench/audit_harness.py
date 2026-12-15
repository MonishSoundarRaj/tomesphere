"""Checks every TomeBench run for harness faults that would favour one tool set (written 2026-11-26, after the
Europe PMC empty-date-range fault, window_rerun.py):

  window   search hits dated outside the question's window, split by whether the agent's dates (clamped to the
           window as tome_agent.py does) formed an empty range
  ids      submitted ids the scorer could not map to a window paper, and how many of those are snapshot papers
           dated inside the window (a mapping fault) rather than papers outside it or not in the snapshot
  errors   tool calls that returned an error, a timeout or an HTTP failure
  capped   questions that hit the 1M-token limit of run_eval.sh (the same for every run), and how many of those have
           no answer

Logs still being written are skipped, so a run in progress is checked as it was before.

    .venv/bin/python -u tomebench/audit_harness.py | tee logs/diag/harness_audit.txt
"""
import glob
import json
import os
import time
import re
import sys
from collections import Counter

import duckdb
from inspect_ai.log import read_eval_log, read_eval_log_samples

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST  # noqa: E402
from report import BENCH, DATA, answer  # noqa: E402
from tasks import ids, norm_id  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
# s2 and hosted: the late DeepSeek runs on the Semantic Scholar API and the hosted service (tomebench/subset.py);
# hosted2: the hosted rerun on the fixed service (2026-11-29)
LANES = {"registry": ("fta", "off", "open", "s2", "hosted", "hosted2"),
         "cite": ("fta", "off", "openc", "s2", "hosted", "hosted2"),
         "read": ("fta", "off", "openc", "s2", "hosted", "hosted2")}
WINDOWS = {r["id"]: r["window"] for f in LANES for line in open(f"{DATA}/{f}.jsonl") for r in [json.loads(line)]}
HIT = re.compile(r"^\s*(?:\d+\.|-) \[([^\]]+)\] (.*)$", re.M)
YEAR = re.compile(r"\((\d{4})(?:\)| · )")
ERR = re.compile(r"^Error|timed out|Too Many Requests|HTTP [45]\d\d|ApiUnavailable", re.I)


def samples(lane: str, task: str) -> list:
    """Like report.best_log, but only finished logs: newest answer per question, an errored one replaced if possible."""
    kept = {}
    for p in sorted(glob.glob(f"{BENCH}/logs/tb/{lane}/*_{task}_*.eval"), reverse=True):
        # A log still being written; a stopped or restarted run also leaves "started", so go by the last write.
        if read_eval_log(p, header_only=True).status == "started" and time.time() - os.path.getmtime(p) < 1800:
            continue
        for x in read_eval_log_samples(p, all_samples_required=False):
            if x.id not in kept or (kept[x.id].error and not x.error):
                kept[x.id] = x
    return list(kept.values())


def check(xs: list) -> dict:
    c = Counter()
    unmapped = Counter()
    window_ids = set(ids().values())
    for x in xs:
        if sum((u.input_tokens or 0) + (u.output_tokens or 0) for u in x.model_usage.values()) >= 0.99e6:
            c["capped"] += 1
            c["capped_noans"] += not answer(x).strip()
        lo, hi = WINDOWS.get(x.id, ("2026-01-01", "2026-05-31"))
        for e in x.events:
            if e.event != "tool":
                continue
            c["calls"] += 1
            res = str(e.result or "")
            if e.error or ERR.search(res[:300]):
                c["errors"] += 1
            if e.function != "search_papers":
                continue
            a = e.arguments or {}
            dmin = max(a["date_min"], lo) if isinstance(a.get("date_min"), str) and a["date_min"] else lo
            dmax = min(a["date_max"], hi) if isinstance(a.get("date_max"), str) and a["date_max"] else hi
            empty = dmin > dmax
            for _, rest in HIT.findall(res):
                ys = YEAR.findall(rest)
                c["hits"] += 1
                if ys and not (lo[:4] <= ys[-1] <= hi[:4]):
                    c["out_empty" if empty else "out_other"] += 1
        if x.scores:
            for pid in filter(None, answer(x).split(",")):
                c["submitted"] += 1
                if pid not in window_ids:
                    unmapped[norm_id(pid)] += 1
    c["_unmapped"] = unmapped
    return c


def in_window_snapshot(keys: set) -> set:
    """Unmapped submitted ids that are snapshot papers dated in the window (any id form the scorer accepts)."""
    if not keys:
        return set()
    con = duckdb.connect()
    con.execute("create temp table k(key varchar)")
    con.executemany("insert into k values (?)", [[k] for k in keys])
    rows = con.execute(f"""select k.key from k join read_parquet('{DIST}/papers/*.parquet') p on k.key in
                           (p.id, lower(p.doi), 'pmid:' || p.pmid, upper(p.pmcid), p.arxiv_id, p.openalex_id)
                           where p.date between '2026-01-01' and '2026-05-31'""").fetchall()
    return {r[0] for r in rows}


def main():
    rows, allun = [], Counter()
    for task, backends in LANES.items():
        for m in MODELS:
            for b in backends:
                xs = samples(f"{m}_{b}", task)
                if xs:
                    c = check(xs)
                    allun.update(c["_unmapped"])
                    rows.append((task, f"{m}_{b}", len(xs), c))
    bad = in_window_snapshot(set(allun))
    print(f"{'task':9}{'run':10}{'q':>5}{'calls':>7}{'err%':>6}{'hits':>7}{'out(empty)':>11}{'out(other)':>11}"
          f"{'submitted':>10}{'unmapped':>9}{'unmapped in window':>19}{'capped':>8}{'(no answer)':>12}")
    for task, lane, n, c in rows:
        un = c["_unmapped"]
        print(f"{task:9}{lane:10}{n:>5}{c['calls']:>7}{100 * c['errors'] / max(1, c['calls']):>6.1f}{c['hits']:>7}"
              f"{c['out_empty']:>11}{c['out_other']:>11}{c['submitted']:>10}{sum(un.values()):>9}"
              f"{sum(v for k, v in un.items() if k in bad):>19}{c['capped']:>8}{c['capped_noans']:>12}")
    print(f"\nunmapped ids that are in-window snapshot papers: {len(bad)}", sorted(bad)[:20])


if __name__ == "__main__":
    main()
