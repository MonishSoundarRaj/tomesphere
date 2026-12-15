"""Registry gold v2: every window paper linked to the question's record in the corrected links table, which is the
released links (release/dist/links until 2026-11-26, now release/out/links_v1_released) plus the links found by pattern in the released full texts and checked against the
registry's id list (release/out/links_text.parquet, from release/text_links.py). The released table took trial and PDB
ids from the live database's columns, which miss about a third of the trial mentions in 2026 papers (ids in tables
and Markdown links; none for bioRxiv / medRxiv).

    .venv/bin/python tomebench/gold_v2.py | tee logs/diag/tb_gold_v2.txt
Writes data/tomebench/registry_gold_v2.json: question id -> gold v2 (sorted release ids). report.py scores against it.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT, connect, read_jsonl  # noqa: E402

TEXT_LINKS = os.path.join(os.path.dirname(DIST), "out", "links_text.parquet")
RELEASED = os.path.join(os.path.dirname(DIST), "out", "links_v1_released", "data_0.parquet")


def main():
    qs = read_jsonl(f"{OUT}/registry.jsonl")
    con = connect()
    linked = {}
    for kind, target, ids in con.sql(f"""
        with u as (select id, kind, upper(target) as target from read_parquet('{RELEASED}') where kind in ('clinicaltrials', 'pdb')
                   union select id, kind, target from read_parquet('{TEXT_LINKS}'))
        select kind, target, list(id) from u join win using (id) group by all""").fetchall():
        linked[(kind, target)] = ids
    out = {q["id"]: sorted(set(q["gold"]) | set(linked.get((q["kind"], q["record_id"].upper()), []))) for q in qs}
    json.dump(out, open(f"{OUT}/registry_gold_v2.json", "w"), indent=0)
    print(f"gold v1 {sum(len(q['gold']) for q in qs)} answers -> v2 {sum(len(v) for v in out.values())}")
    for kind in ("clinicaltrials", "pdb"):
        sub = [q for q in qs if q["kind"] == kind]
        a, b = sum(len(q["gold"]) for q in sub), sum(len(out[q["id"]]) for q in sub)
        print(f"  {kind}: {a} -> {b}; released links cover {a / b:.1%}; questions changed "
              f"{sum(1 for q in sub if len(out[q['id']]) != len(q['gold']))} of {len(sub)}; largest v2 set "
              f"{max(len(out[q['id']]) for q in sub)}")


if __name__ == "__main__":
    main()
