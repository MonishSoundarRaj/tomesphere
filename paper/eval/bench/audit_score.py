"""Error rates from the quality audit: statements (summary, contribution, findings), paper type and
linked entities, overall and by entity type, with Wilson 95% intervals. With a second judge file,
also the agreement between the two judges; with a human labels file (from audit_sheet.html), the
agreement between the judge and the human on the hand-checked papers.

    .venv/bin/python audit_score.py logs/audit/sample200.jsonl logs/audit/judge_glm-5.3.jsonl [SECOND_JUDGE.jsonl] [--human HUMAN.json]
"""
import json
import math
import sys
from collections import Counter, defaultdict

from audit_judge import entity_items


def wilson(k: int, n: int) -> str:
    if n == 0:
        return "n/a"
    p, z = k / n, 1.96
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return f"{k}/{n} = {100 * p:.1f}% (95% CI {100 * (c - h):.1f}-{100 * (c + h):.1f}%)"


def load_judge(path: str) -> dict:
    out = {}
    for r in map(json.loads, open(path)):
        if "verdict" in r:
            out[r["id"]] = r["verdict"]
    return out


def items(paper: dict, v: dict):
    """Per-item labels for one paper: ('S', kind, verdict) and ('E', type, in_text, verdict)."""
    kinds = [k for k, t in [("summary", paper["tldr"]), ("contribution", paper["contribution"])] + [("finding", f) for f in paper["findings"]] if t]
    stmts = {s["item"]: s for s in v.get("statements", [])}
    ents = {e["item"]: e for e in v.get("entities", [])}
    s = [(kind, stmts.get(f"S{i + 1}", {}).get("verdict")) for i, kind in enumerate(kinds)]
    e = [(t, ents.get(f"E{i + 1}", {}).get("in_text"), ents.get(f"E{i + 1}", {}).get("verdict"))
         for i, (t, _) in enumerate(entity_items(paper["entities"]))]
    return s, (v.get("paper_type") or {}).get("verdict"), e


def report(papers: list, judge: dict, name: str):
    print(f"== {name}: {len(judge)} of {len(papers)} papers judged")
    stmt, kinds, paper_err, ptype, ent, etype, missing = Counter(), defaultdict(Counter), 0, Counter(), Counter(), defaultdict(Counter), 0
    n_ent_papers = ent_paper_err = 0
    for p in papers:
        if p["id"] not in judge:
            continue
        s, t, e = items(p, judge[p["id"]])
        missing += sum(v is None for _, v in s) + sum(v is None for *_, v in e)
        bad_s = [v for _, v in s if v in ("unsupported", "contradicted")]
        for kind, v in s:
            stmt[v] += 1
            kinds[kind][v] += 1
        paper_err += bool(bad_s)
        ptype[t] += 1
        if e:
            n_ent_papers += 1
            ent_paper_err += any(v != "correct" for *_, v in e)
        for typ, in_text, v in e:
            ent[v] += 1
            etype[typ][v] += 1
            ent["not_in_text"] += in_text is False
    n_p = sum(1 for p in papers if p["id"] in judge)
    n_s = sum(stmt.values())
    print(f"statements: {sum(stmt.values())}; {dict(stmt)}")
    print("  wrong (unsupported or contradicted):", wilson(stmt["unsupported"] + stmt["contradicted"], n_s))
    print("  contradicted only:", wilson(stmt["contradicted"], n_s))
    for kind, c in kinds.items():
        print(f"  {kind}: wrong", wilson(c["unsupported"] + c["contradicted"], sum(c.values())))
    print("papers with at least one wrong statement:", wilson(paper_err, n_p))
    print("paper type wrong:", wilson(ptype["wrong"], sum(ptype.values())))
    n_e = ent["correct"] + ent["wrong_concept"] + ent["wrong_type"] + ent[None]
    print(f"entities: {n_e}; correct {ent['correct']}, wrong_concept {ent['wrong_concept']}, wrong_type {ent['wrong_type']}, mention not in text {ent['not_in_text']}")
    print("  wrong (concept or type):", wilson(ent["wrong_concept"] + ent["wrong_type"], n_e))
    for typ, c in sorted(etype.items()):
        print(f"  {typ}: wrong", wilson(c["wrong_concept"] + c["wrong_type"], sum(c.values())))
    print("papers with entities that have at least one wrong entity:", wilson(ent_paper_err, n_ent_papers))
    if missing:
        print(f"(judge left {missing} items without a verdict)")


def agreement(papers, a: dict, b: dict, label: str):
    sa = sb = ea = eb = 0
    s_same = s_n = e_same = e_n = 0
    for p in papers:
        if p["id"] not in a or p["id"] not in b:
            continue
        s1, _, e1 = items(p, a[p["id"]])
        s2, _, e2 = items(p, b[p["id"]])
        for (_, x), (_, y) in zip(s1, s2):
            if x and y:
                ok1, ok2 = x == "supported", y == "supported"
                s_n += 1
                s_same += ok1 == ok2
                sa += not ok1
                sb += not ok2
        for (_, _, x), (_, _, y) in zip(e1, e2):
            if x and y:
                ok1, ok2 = x == "correct", y == "correct"
                e_n += 1
                e_same += ok1 == ok2
                ea += not ok1
                eb += not ok2
    print(f"== agreement {label}: statements {s_same}/{s_n} same (wrong: {sa} vs {sb}); entities {e_same}/{e_n} same (wrong: {ea} vs {eb})")


def human_as_judge(papers, human: dict) -> dict:
    """Human labels from audit_sheet.html: {id: {"S1": "ok"|"wrong", "E1": "ok"|"wrong", "T": ...}}."""
    out = {}
    for p in papers:
        h = human.get(p["id"])
        if not h:
            continue
        s, _, e = items(p, {})
        out[p["id"]] = {
            "statements": [{"item": f"S{i + 1}", "verdict": "supported" if h.get(f"S{i + 1}") == "ok" else "unsupported"} for i in range(len(s))],
            "paper_type": {"verdict": "correct" if h.get("T") == "ok" else "wrong"},
            "entities": [{"item": f"E{i + 1}", "in_text": True, "verdict": "correct" if h.get(f"E{i + 1}") == "ok" else "wrong_concept"} for i in range(len(e))],
        }
    return out


def main(argv):
    human_path = None
    if "--human" in argv:
        i = argv.index("--human")
        human_path = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    papers = [json.loads(l) for l in open(argv[0])]
    judges = [(path, load_judge(path)) for path in argv[1:]]
    for path, j in judges:
        report(papers, j, path)
    if len(judges) == 2:
        agreement(papers, judges[0][1], judges[1][1], "judge 1 vs judge 2")
    if human_path:
        h = human_as_judge(papers, json.load(open(human_path)))
        report(papers, h, "human")
        agreement(papers, judges[0][1], h, "judge 1 vs human")


if __name__ == "__main__":
    main(sys.argv[1:])
