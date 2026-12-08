"""Gold completeness check: papers the agents returned that are not in the answer set (gold v2 for registry), checked against the paper's own
text without a model. Registry: does the title, abstract, body, tables or figure legends contain the record id?
Cite: does the reference list hold both cited papers (by DOI, or by the first 60 characters of the title)?
Each extra is true (meets the condition, so the gold missed it), false, outside the window, or no text (unverifiable).

    .venv/bin/python tomebench/audit_extras.py | tee logs/diag/tb_audit_extras.txt
Writes data/tomebench/audit_extras.jsonl (one row per question and extra paper, with the lanes that returned it).
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT, connect, read_jsonl, write_jsonl  # noqa: E402
from report import LANES, best_log  # noqa: E402
from tasks import to_release  # noqa: E402


def extras(fam: str, questions: dict) -> dict:
    """(question id, paper id) -> lanes that returned that paper and it is not in the gold."""
    out = defaultdict(set)
    for lane in LANES:
        log = best_log(lane, fam)
        for s in (log.samples or []) if log else []:
            sc = next(iter((s.scores or {}).values()), None)
            if not sc or not sc.answer or s.id not in questions:
                continue
            for pid in sc.answer.split(","):
                pid = to_release(pid)
                if pid and pid not in questions[s.id]["gold"]:
                    out[(s.id, pid)].add(lane)
    return out


def main():
    con = connect()
    con.sql(f"create view ft as select id, title, abstract, body_md, tables, figures, \"references\" from "
            f"read_parquet('{DIST}/fulltext/*.parquet') union all by name select id, title, abstract, body_md, tables, "
            f"figures, \"references\" from read_parquet('{DIST}/fulltext_arxiv/*.parquet')")
    rows = []
    for fam in ("registry", "cite"):
        qs = {q["id"]: q for q in read_jsonl(f"{OUT}/{fam}.jsonl")}
        if fam == "registry":  # score against gold v2 (tomebench/gold_v2.py)
            for qid, g in json.load(open(f"{OUT}/registry_gold_v2.json")).items():
                qs[qid]["gold"], qs[qid]["n_gold"] = g, len(g)
        ex = extras(fam, qs)
        pids = sorted({p for _, p in ex})
        if not pids:
            continue
        con.execute("create or replace temp table x(id varchar)")
        con.executemany("insert into x values (?)", [(p,) for p in pids])
        in_win = {r[0] for r in con.sql("select x.id from x join win using (id)").fetchall()}
        text = {r[0]: r[1:] for r in con.sql(
            "select ft.id, upper(concat_ws(' ', ft.title, ft.abstract, ft.body_md, ft.tables::varchar, ft.figures::varchar)), "
            "ft.\"references\" from ft join x using (id)").fetchall()}
        meta = {}
        if fam == "cite":
            ab = sorted({q[k] for q in qs.values() for k in ("paper_a", "paper_b")})
            con.execute("create or replace temp table y(id varchar)")
            con.executemany("insert into y values (?)", [(p,) for p in ab])
            meta = {r[0]: (r[1], r[2]) for r in con.sql(
                "select p.id, lower(p.doi), lower(left(regexp_replace(p.title, '[^A-Za-z0-9 ]', '', 'g'), 60)) "
                "from read_parquet('" + DIST + "/papers/*.parquet') p join y using (id)").fetchall()}
        for (qid, pid), lanes in sorted(ex.items()):
            q = qs[qid]
            if pid not in in_win:
                verdict = "outside window"
            elif pid not in text:
                verdict = "no text"
            elif fam == "registry":
                verdict = "true" if re.search(rf"(?<![A-Z0-9]){re.escape(q['record_id'].upper())}(?![A-Z0-9])", text[pid][0]) else "false"
            else:
                refs = text[pid][1] or []
                dois = {(r.get("doi") or "").lower() for r in refs}
                blob = " ".join(re.sub(r"[^a-z0-9 ]", "", (r.get("text") or "").lower()) for r in refs)

                def cites(p):
                    doi, title = meta.get(p, ("", ""))
                    return bool(doi and doi in dois) or bool(title and len(title) > 20 and title in blob)
                verdict = "true" if cites(q["paper_a"]) and cites(q["paper_b"]) else "false"
            rows.append({"family": fam, "question": qid, "paper": pid, "verdict": verdict, "lanes": sorted(lanes),
                         "n_gold": q["n_gold"]})
        c = Counter(r["verdict"] for r in rows if r["family"] == fam)
        true_q = Counter(r["question"] for r in rows if r["family"] == fam and r["verdict"] == "true")
        print(f"{fam}: {sum(c.values())} extra (question, paper) pairs from {len({q for q, _ in ex})} questions: {dict(c)}; "
              f"{len(true_q)} questions have a missed answer ({sum(true_q.values())} papers, vs "
              f"{sum(q['n_gold'] for q in qs.values())} gold)")
    write_jsonl(f"{OUT}/audit_extras.jsonl", rows)


if __name__ == "__main__":
    main()
