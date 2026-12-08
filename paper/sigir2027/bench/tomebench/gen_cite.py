"""Citation questions: find every Jan-May 2026 paper that cites both of two given papers.

The answer set comes from the snapshot's citation edges (OpenAlex plus the papers' parsed reference lists). Each of
the two papers has at most 100 citing papers in the snapshot, so the citations tool can list all of them, and each
also has window citers that do not cite the other one, so listing one paper's citers is not enough.

    .venv/bin/python -u tomebench/gen_cite.py | tee logs/console/tomebench_gen_cite.txt
"""
import random

from common import OUT, WINDOW, connect, write_jsonl

N = 200
SEED = 20261122
QUESTION = ('Find all papers in the collection dated between 1 January 2026 and 31 May 2026 that cite both '
            '"{ta}" ({ya}) and "{tb}" ({yb}).')


def main():
    con = connect(threads=10)
    con.sql("create temp table e as select distinct c.citing_id, c.cited_id from citations c join win on win.id = c.citing_id "
            "where c.cited_id <> c.citing_id")
    print("window edges:", con.sql("select count(*), count(distinct citing_id), count(distinct cited_id) from e").fetchall(), flush=True)
    con.sql("""create temp table elig as
               select c.cited_id id, count(distinct c.citing_id) n_all from citations c
               where c.cited_id in (select distinct cited_id from e) group by c.cited_id having count(distinct c.citing_id) between 10 and 100""")
    con.sql("create temp table nwin as select cited_id id, count(*) n_win from e where cited_id in (select id from elig) group by cited_id")
    con.sql("create temp table ee as select e.* from e join elig on elig.id = e.cited_id")
    pairs = con.sql("""
        select a.cited_id a, b.cited_id b, list(a.citing_id order by a.citing_id) gold
        from ee a join ee b on a.citing_id = b.citing_id and a.cited_id < b.cited_id
        group by 1, 2 having count(*) between 2 and 8""")
    con.sql("create temp table pr as select * from pairs")
    print("pairs co-cited by 2-8 window papers:", con.sql("select count(*) from pr").fetchall()[0][0], flush=True)
    rows = con.sql("""
        select pr.a, pr.b, pr.gold, na.n_win, nb.n_win, ea.n_all, eb.n_all,
               pa.title, pa.date, pa.source, pb.title, pb.date, pb.source
        from pr join nwin na on na.id = pr.a join nwin nb on nb.id = pr.b
                join elig ea on ea.id = pr.a join elig eb on eb.id = pr.b
                join papers pa on pa.id = pr.a join papers pb on pb.id = pr.b
        where na.n_win >= len(pr.gold) + 2 and nb.n_win >= len(pr.gold) + 2
          and length(pa.title) > 15 and length(pb.title) > 15 and lower(pa.title) <> lower(pb.title)""").fetchall()
    print("pairs where each paper also has other window citers:", len(rows), flush=True)
    rnd = random.Random(SEED)
    rnd.shuffle(rows)
    arxiv = [r for r in rows if r[9] == "arxiv" and r[12] == "arxiv"]
    bio = [r for r in rows if r[9] != "arxiv" and r[12] != "arxiv"]
    out, used = [], set()
    for group, n in ((arxiv, N // 2), (bio, N - N // 2)):
        k = 0
        for a, b, gold, nwa, nwb, naa, nab, ta, da, sa, tb, db, sb in group:
            if k == n:
                break
            if a in used or b in used:  # each paper in at most one question
                continue
            used |= {a, b}
            k += 1
            out.append({"id": f"cite-{len(out):03d}", "family": "cite", "domain": "arxiv" if sa == "arxiv" else "bio",
                        "question": QUESTION.format(ta=ta.strip(), ya=(da or "")[:4], tb=tb.strip(), yb=(db or "")[:4]),
                        "paper_a": a, "paper_b": b, "gold": list(gold), "n_gold": len(gold),
                        "a_window_citers": nwa, "b_window_citers": nwb, "a_all_citers": naa, "b_all_citers": nab,
                        "window": list(WINDOW)})
        print(f"kept {k} {'arXiv' if group is arxiv else 'biomedical'} pairs of {len(group):,}", flush=True)
    write_jsonl(f"{OUT}/cite.jsonl", out)
    print(f"wrote {len(out)} questions, {sum(r['n_gold'] for r in out)} answers")


if __name__ == "__main__":
    main()
