"""How closed is the registry gold set? (written 2026-11-27) The gold papers are the window papers the snapshot links
to the record. Here every window paper whose full text, title or abstract holds the record's identifier in any form
(NCT04792463, NCT 04792463 or the bare number 04792463; a PDB code as one word) is a candidate the links may have
missed. For each find-all run we count the submitted papers that are not gold but are such candidates, and score the
run again with them counted as correct: an upper bound on what the closed gold set costs it, since a bare number or
a four-character code can also appear for other reasons.

    .venv/bin/python -u tomebench/gold_misses.py | tee logs/diag/gold_misses.txt
"""
import json
import os
import re
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import DATA, answer, best_log, collection, gold_v3, paired_p  # noqa: E402
from retrieval_eval import REL, tm  # noqa: E402
from tasks import to_release  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
LO, HI = "2026-01-01", "2026-05-31"


def mentions(questions: list[dict]) -> dict:
    """question id -> window papers whose text holds the record's identifier in some form."""
    win, out = collection(), {}
    ft = tm.tantivy.Index.open(os.path.join(REL, "offline_index", "bm25_fulltext"))
    ta = tm.tantivy.Index.open(os.path.join(REL, "offline_index", "bm25"))
    rq, _ = ft.parse_query_lenient(f"date:[{LO} TO {HI}]", ["date"])
    for q in questions:
        rid = q["record_id"].lower()
        toks = [rid] + ([rid[3:]] if rid.startswith("nct") else [])
        found = set()
        for idx, fields, extra in ((ft, ["body"], rq), (ta, ["title", "abstract", "tldr"], None)):
            p, _ = idx.parse_query_lenient(" OR ".join(toks), fields)
            query = tm.tantivy.Query.boolean_query([(tm.tantivy.Occur.Must, p)] + ([(tm.tantivy.Occur.Must, extra)] if extra else []))
            s = idx.searcher()
            found |= {s.doc(a)["id"][0] for _, a in s.search(query, 2000).hits}
        out[q["id"]] = found & win
    return out


def prf(gold: set, got: list) -> tuple:
    hit = len(gold & set(got))
    r, p = hit / len(gold), (hit / len(got) if got else 0.0)
    return r, p, 2 * p * r / (p + r) if p + r else 0.0


def main():
    gold = gold_v3()
    qs = [r for line in open(f"{DATA}/registry.jsonl") for r in [json.loads(line)] if r["id"] in gold]
    men = mentions(qs)
    extra = {q: m - set(gold[q]) for q, m in men.items()}
    n_gold = sum(len(v) for v in gold.values())
    print(f"{len(qs)} registry questions, {n_gold} gold papers; window papers with the identifier in their text: "
          f"{sum(len(m) for m in men.values())}, of them not gold: {sum(len(v) for v in extra.values())} "
          f"(in {sum(1 for v in extra.values() if v)} questions); gold papers whose indexed text holds it: "
          f"{sum(len(men[q] & set(gold[q])) for q in men)}")
    print("\nrun              submitted not gold   of them holding the id   F1 as scored   F1 counting them correct")
    res = {}
    for m in MODELS:
        for b in ("fta", "open", "off"):
            log = best_log(f"{m}_{b}", "registry")
            if not log:
                continue
            fp = cand = 0
            a, z = {}, {}
            for x in log.samples or []:
                if x.error or not x.scores or x.id not in gold:
                    continue
                got = [i for i in dict.fromkeys(to_release(s) for s in answer(x).split(",") if s) if i in collection()]
                g = set(gold[x.id])
                wrong = [i for i in got if i not in g]
                fp += len(wrong)
                cand += sum(1 for i in wrong if i in extra[x.id])
                a[x.id] = prf(g, got)[2]
                z[x.id] = prf(g | (set(wrong) & extra[x.id]), got)[2]
            res[m, b] = (a, z)
            print(f"  {m}_{b:5}        {fp:6}               {cand:6}                 {np.mean(list(a.values())):.3f}"
                  f"          {np.mean(list(z.values())):.3f}")
    print("\nfull text vs Europe PMC with those papers counted as correct in both runs (paired sign-flip):")
    for m in MODELS:
        if (m, "fta") in res and (m, "open") in res:
            x, y = res[m, "fta"][1], res[m, "open"][1]
            q = sorted(set(x) & set(y))
            print(f"  {m}  {np.mean([x[i] for i in q]):.3f} vs {np.mean([y[i] for i in q]):.3f}  "
                  f"p={paired_p([x[i] for i in q], [y[i] for i in q]):.4f}")
    with open(os.path.join(os.path.dirname(DATA), "..", "logs", "diag", "gold_miss_candidates.tsv"), "w") as f:
        f.write("question\trecord\tpaper\n")
        for q in qs:
            for pid in sorted(extra[q["id"]]):
                f.write(f"{q['id']}\t{q['record_id']}\t{pid}\n")


if __name__ == "__main__":
    main()
