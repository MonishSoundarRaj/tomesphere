"""Trace check of the 2026-11-30 reading rerun (get_full_text with offset) against the runs before it (logs/tb_read16k).
Inspect cuts a tool result over 16 KiB in the middle (inspect_ai/_util/text.py truncate_str: the first 8 KiB and the
last 8 KiB), so before the offset an agent saw a paper's first ~8K characters and the end of what it asked for
(default max_chars 24000: characters ~16K-24K), and the middle never. Per question, from the traces: did any
get_full_text result on the gold paper that reached the agent hold the evidence sentence? If the gain is real, the
old misses sit in questions whose evidence the agent never saw, and the new runs see it.

    .venv/bin/python tomebench/read_offset_check.py | tee logs/diag/read_offset_check.txt
"""
import glob
import json
import os
import sys
import warnings
from collections import Counter
from types import SimpleNamespace

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inspect_ai.log import read_eval_log  # noqa: E402
from failures import outcome  # noqa: E402
from report import BENCH, DATA, best_log, per_question, to_release  # noqa: E402

LANES = [f"{m}_{b}" for b in ("off", "fta", "openc") for m in ("ds", "qw", "go", "ge")] + ["ds_fta_abl_sft"]
QS = {r["id"]: r for r in map(json.loads, open(f"{DATA}/read.jsonl"))}


def norm(s: str) -> str:
    return "".join(c for c in s.lower() if c.isalnum())


def old_log(lane: str):
    kept = {}
    for p in sorted(glob.glob(f"{BENCH}/logs/tb_read16k/{lane}/*_read_*.eval"), reverse=True):
        for x in read_eval_log(p).samples or []:
            if x.id not in kept or (kept[x.id].error and not x.error):
                kept[x.id] = x
    return SimpleNamespace(samples=list(kept.values()))


def seen(x) -> tuple[bool, bool]:
    """(the agent opened the gold paper's full text, a result it got held the evidence sentence)"""
    q = QS[x.id]
    ev = norm(q.get("evidence") or "")[:80]
    reads = [e for e in x.events if e.event == "tool" and e.function == "get_full_text"
             and to_release(str((e.arguments or {}).get("id", ""))) in q["gold"]]
    return bool(reads), bool(ev) and any(ev in norm(str(e.result)) for e in reads)


def view(log) -> dict:
    """question id -> (correct, opened full text, saw evidence, domain)"""
    pq = per_question(log, "read")
    return {x.id: (pq[x.id][0], *seen(x), QS[x.id]["domain"]) for x in log.samples if x.id in pq}


def main():
    print("Per run: questions whose gold full text the agent opened; of those, the share where the evidence reached it,"
          "\nand accuracy when it did / did not. Old = before the offset (Inspect's 8+8 KiB view), new = with it.\n")
    print(f"{'lane':15} {'acc old→new':>13}   {'opened':>9}   {'evidence seen':>15}   {'acc seen / not seen (old)':>26}"
          f"   {'wrong→right: evidence unseen old, seen new':>12}")
    for lane in LANES:
        new_log = best_log(lane, "read")
        if not new_log:
            print(f"{lane:15} (no new run yet)")
            continue
        o, n = view(old_log(lane)), view(new_log)
        both = [q for q in QS if q in o and q in n]
        acc = lambda v, qs: sum(v[q][0] for q in qs) / max(1, len(qs))  # noqa: E731
        op = lambda v: [q for q in both if v[q][1]]  # noqa: E731
        sh = lambda v: sum(v[q][2] for q in op(v)) / max(1, len(op(v)))  # noqa: E731
        s_old = [q for q in op(o) if o[q][2]]
        u_old = [q for q in op(o) if not o[q][2]]
        up = [q for q in both if n[q][0] > o[q][0]]
        up_why = sum(not o[q][2] and n[q][2] for q in up)
        print(f"{lane:15} {acc(o, both):.3f}→{acc(n, both):.3f}   {len(op(o)):3}→{len(op(n)):3}   "
              f"{sh(o):5.2f}→{sh(n):.2f}     {acc(o, s_old):.3f} (n={len(s_old):3}) / {acc(o, u_old):.3f} (n={len(u_old):3})"
              f"   {up_why:3} of {len(up):3}")
    print("\nEurope PMC by domain (new runs): share of questions per outcome (tomebench/failures.py)")
    for lane in [f"{m}_openc" for m in ("so", "ds", "qw", "go", "ge")] + ["so_fta", "ds_fta"]:  # so_*: Claude, 2026-12-13
        log = best_log(lane, "read")
        if not log:
            continue
        pq = per_question(log, "read")
        for d in ("arxiv", "bio"):
            c = Counter(outcome("read", x, pq[x.id]) for x in log.samples if x.id in pq and QS[x.id]["domain"] == d)
            k = sum(c.values())
            print(f"  {lane:9} {d:5} n={k:3}  " + "  ".join(f"{w} {v / k:.2f}" for w, v in c.most_common()))


if __name__ == "__main__":
    main()
