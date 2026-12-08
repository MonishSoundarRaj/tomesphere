"""Registry gold vs a direct scan of the text: every window paper whose title, abstract, body, tables or figure
legends contain a question's record id (word-bounded, any case). Measures how complete the links-table gold is.

    .venv/bin/python tomebench/gold_textscan.py | tee logs/diag/tb_gold_textscan.txt
Writes data/tomebench/registry_textscan.json: question id -> {"text": [papers matched in text], "gold_no_text": [...]}.
"""
import json
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT, connect, read_jsonl  # noqa: E402


def main():
    qs = read_jsonl(f"{OUT}/registry.jsonl")
    by_rec = {q["record_id"].upper(): q for q in qs}
    pattern = "(?:^|[^A-Z0-9])(" + "|".join(re.escape(r) for r in sorted(by_rec)) + ")(?:[^A-Z0-9]|$)"
    con = connect()
    hits = defaultdict(set)
    with_text = set()
    for t in ("fulltext", "fulltext_arxiv"):
        rows = con.execute(
            f"select f.id, list_distinct(regexp_extract_all(upper(concat_ws(' ', f.title, f.abstract, f.body_md, "
            f"f.tables::varchar, f.figures::varchar)), ?, 1)) from read_parquet('{DIST}/{t}/*.parquet') f "
            f"join win using (id)", [pattern]).fetchall()
        for pid, recs in rows:
            with_text.add(pid)
            for r in recs or []:
                hits[r].add(pid)
    out, missed, extra_gold, n_gold, n_gold_text = {}, 0, 0, 0, 0
    for rec, q in by_rec.items():
        gold = set(q["gold"])
        text = hits.get(rec, set())
        gold_text = {p for p in gold if p in with_text}
        out[q["id"]] = {"text": sorted(text), "missed_by_gold": sorted(text - gold), "gold_not_in_text": sorted(gold_text - text),
                        "gold_no_text": sorted(gold - with_text)}
        missed += len(text - gold)
        extra_gold += len(gold_text - text)
        n_gold += len(gold)
        n_gold_text += len(gold_text)
    json.dump(out, open(f"{OUT}/registry_textscan.json", "w"), indent=0)
    print(f"window papers with text: {len(with_text)}")
    print(f"gold answers: {n_gold}; with text: {n_gold_text}; with text but id not found in it: {extra_gold}")
    print(f"papers whose text has the id but are not in the gold: {missed} "
          f"({sum(1 for v in out.values() if v['missed_by_gold'])} of {len(qs)} questions)")
    for kind in ("trial", "pdb"):
        sub = [v for k, v in out.items() if k.startswith(kind)]
        print(f"  {kind}: missed {sum(len(v['missed_by_gold']) for v in sub)}, gold not in text "
              f"{sum(len(v['gold_not_in_text']) for v in sub)}, gold without text {sum(len(v['gold_no_text']) for v in sub)}")


if __name__ == "__main__":
    main()
