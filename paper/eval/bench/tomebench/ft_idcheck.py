"""The no-agent check of tomebench/epmc_idcheck.py on the snapshot's own search: search each registry record id in
the released title/abstract/summary index and in the window full-text index (build_ft_index.py), keep hits inside
the window, and score against gold v2. Same question as for Europe PMC: what does search return once the id is known?

    .venv/bin/python tomebench/ft_idcheck.py | tee logs/diag/tb_ft_idcheck.txt
"""
import json
import os
import sys

import tantivy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import OUT, WINDOW, read_jsonl  # noqa: E402

REL = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../release"))


def ids_for(index: tantivy.Index, fields: list[str], rid: str, dated: bool) -> set[str]:
    q, _ = index.parse_query_lenient(rid, fields)
    s = index.searcher()
    out = set()
    for _, a in s.search(q, 2000).hits:
        d = s.doc(a)
        date = d["date"][0] if d["date"] else ""
        if not dated or WINDOW[0] <= date <= WINDOW[1]:
            out.add(d["id"][0])
    return out


def main():
    gold = json.load(open(f"{OUT}/registry_gold_v2.json"))
    main_ix = tantivy.Index.open(f"{REL}/offline_index/bm25")
    ft_ix = tantivy.Index.open(f"{OUT}/bm25_fulltext_window")
    rows = []
    for q in read_jsonl(f"{OUT}/registry.jsonl"):
        g = set(gold[q["id"]])
        a = ids_for(main_ix, ["title", "abstract", "tldr"], q["record_id"], True)
        b = ids_for(ft_ix, ["body"], q["record_id"], True)
        rows.append((q["kind"], len(g & a) / len(g), len(g & b) / len(g), len(b)))
    for kind in ("clinicaltrials", "pdb", None):
        sub = [r for r in rows if kind is None or r[0] == kind]
        n = len(sub)
        print(f"{kind or 'all':15} n={n} recall: title/abstract/summary search {sum(r[1] for r in sub) / n:.3f} · "
              f"full-text search {sum(r[2] for r in sub) / n:.3f} (all found {sum(r[2] == 1 for r in sub) / n:.3f}, "
              f"hits per question {sum(r[3] for r in sub) / n:.1f})")


if __name__ == "__main__":
    main()
