"""The question subset for the late agent runs (written 2026-11-28): DeepSeek on the hosted service (ds_hosted) and on
the Semantic Scholar API (ds_s2) could not finish every find-all question before the Workers AI credits end, so they
run a stratified random 100 of each find-all family (seed 20261128): registry 72 trial + 28 PDB questions (the 200:78
split of gold v3), cite 50 arXiv + 50 biomedical. Reading questions run in full. Every comparison with these runs
uses the same questions in the other run.

    .venv/bin/python tomebench/subset.py              # writes data/tomebench/subset_late.json
    .venv/bin/python tomebench/subset.py todo ds_s2 registry   # comma-separated subset ids the lane has not finished
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import DATA, best_log, gold_v3  # noqa: E402

PATH = f"{DATA}/subset_late.json"
SEED = 20261128


def build() -> dict:
    rng = random.Random(SEED)
    gold = gold_v3()
    reg = [json.loads(line)["id"] for line in open(f"{DATA}/registry.jsonl")]
    reg = [i for i in reg if i in gold]
    cite = [json.loads(line)["id"] for line in open(f"{DATA}/cite.jsonl")]
    bio = set(open(f"{DATA}/cite_bio_ids.txt").read().strip().split(","))
    pick = lambda xs, k: sorted(rng.sample(xs, k))  # noqa: E731
    return {"seed": SEED,
            "registry": pick([i for i in reg if i.startswith("trial")], 72) + pick([i for i in reg if i.startswith("pdb")], 28),
            "cite": pick([i for i in cite if i not in bio], 50) + pick([i for i in cite if i in bio], 50)}


def subset() -> dict:
    return json.load(open(PATH))


def todo(lane: str, task: str) -> list[str]:
    """The subset ids (for read, every id: reading runs in full) the lane has not finished."""
    log = best_log(lane, task)
    done = {x.id for x in (log.samples if log else []) or [] if not x.error and x.scores}
    qs = subset()[task] if task in ("registry", "cite") else [json.loads(line)["id"] for line in open(f"{DATA}/{task}.jsonl")]
    return [i for i in qs if i not in done]


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "todo":
        print(",".join(todo(sys.argv[2], sys.argv[3])))
    else:
        if os.path.exists(PATH):
            sys.exit(f"{PATH} exists; the subset is fixed")
        json.dump(build(), open(PATH, "w"), indent=1)
        s = subset()
        print(f"wrote {PATH}: registry {len(s['registry'])}, cite {len(s['cite'])}")
