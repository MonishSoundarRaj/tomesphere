"""How much does it matter that a preprint and its journal version are separate records? (written 2026-11-27)
Pairs in the window: a paper whose published_doi is another window paper, or two window papers with the same title. Each find-all run is scored as in the paper
and again with each pair merged into one paper (a hit on either version counts once), and we count the submitted
papers that are not gold but are the other version of a gold paper.

    .venv/bin/python -u tomebench/version_twins.py | tee logs/diag/version_twins.txt
"""
import os
import sys

import duckdb
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST  # noqa: E402
from report import answer, best_log, cite_gold, collection, gold_v3, paired_p  # noqa: E402
from tasks import ids, norm_id, to_release  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]


def twins() -> dict:
    """window paper -> the other version of it in the window."""
    c = duckdb.connect()
    c.execute("create temp table w(id varchar)")
    c.executemany("insert into w values (?)", [[i] for i in collection()])
    rows = c.sql(f"""select id, published_doi from w join read_parquet('{DIST}/papers/*.parquet') using (id)
                     where published_doi is not null""").fetchall()
    idmap, out = ids(), {}
    for pid, doi in rows:
        j = idmap.get(norm_id(doi))
        if j and j != pid:
            out[pid], out[j] = j, pid
    # Versions the metadata does not link: the same title (letters and digits only, 30+ characters), two records.
    by_title = {}
    for pid, t in c.sql(f"""select id, regexp_replace(lower(title), '[^a-z0-9]', '', 'g') from w
                           join read_parquet('{DIST}/papers/*.parquet') using (id) where title is not null""").fetchall():
        if len(t) >= 30:
            by_title.setdefault(t, []).append(pid)
    for group in by_title.values():
        if len(group) == 2 and group[0] not in out and group[1] not in out:
            out[group[0]], out[group[1]] = group[1], group[0]
    return out


def score(gold: set, got: list, rep) -> tuple:
    g, a = {rep(x) for x in gold}, list(dict.fromkeys(rep(x) for x in got))
    hit = len(g & set(a))
    r, p = hit / len(g), (hit / len(a) if a else 0.0)
    return r, p, 2 * p * r / (p + r) if p + r else 0.0


def main():
    tw = twins()
    rep = lambda x: min(x, tw.get(x, x))  # noqa: E731
    golds = {"registry": gold_v3(), "cite": cite_gold()}
    print(f"window papers with their other version also in the window: {len(tw)} ({len(tw) // 2} pairs)")
    for task, gold in golds.items():
        gp = {g for v in gold.values() for g in v}
        print(f"{task}: {sum(1 for g in gp if g in tw)} of {len(gp)} gold papers have their other version in the window, "
              f"{sum(1 for g in gp if tw.get(g) in gp)} of them as gold too")
    print("\nrun              questions  F1 as scored  F1 versions merged  submitted other version of a gold paper")
    merged = {}
    for task, gold in golds.items():
        for m in MODELS:
            for b in ("fta", "open" if task == "registry" else "openc", "off"):
                log = best_log(f"{m}_{b}", task)
                if not log:
                    continue
                a, z, twin_hits, qids = [], [], 0, []
                for x in log.samples or []:
                    if x.error or not x.scores or x.id not in gold:
                        continue
                    got = [i for i in dict.fromkeys(to_release(s) for s in answer(x).split(",") if s) if i in collection()]
                    g = set(gold[x.id])
                    a.append(score(g, got, lambda i: i)[2])
                    z.append(score(g, got, rep)[2])
                    twin_hits += sum(1 for i in got if i not in g and tw.get(i) in g)
                    qids.append(x.id)
                merged[m, b, task] = dict(zip(qids, z))
                orig = dict(zip(qids, a))
                merged[m, b, task, "orig"] = orig
                print(f"  {m}_{b:6} {task:8} {len(a):5}   {np.mean(a):.3f}         {np.mean(z):.3f}               {twin_hits}")
    print("\nfull text vs Europe PMC, both runs scored with versions merged (paired sign-flip, same questions):")
    for task in golds:
        for m in MODELS:
            b = "open" if task == "registry" else "openc"
            if (m, "fta", task) not in merged or (m, b, task) not in merged:
                continue
            x, y = merged[m, "fta", task], merged[m, b, task]
            q = sorted(set(x) & set(y))
            xo, yo = merged[m, "fta", task, "orig"], merged[m, b, task, "orig"]
            print(f"  {m} {task:8} n={len(q)}  merged {np.mean([x[i] for i in q]):.3f} vs {np.mean([y[i] for i in q]):.3f} "
                  f"p={paired_p([x[i] for i in q], [y[i] for i in q]):.4f}   (as scored {np.mean([xo[i] for i in q]):.3f} vs "
                  f"{np.mean([yo[i] for i in q]):.3f})")


if __name__ == "__main__":
    main()
