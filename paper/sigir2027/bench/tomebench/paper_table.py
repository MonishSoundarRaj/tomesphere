"""The benchmark table for the paper (../tables/tomebench.tex) and the other numbers its text quotes, from the same logs
and scoring as report.py: registry on gold v3, answers recovered alike for every run (report.answer), cite split into
the 100 biomedical pairs (which every back end ran) and the 100 arXiv pairs (which Europe PMC has no citation data for).
The Europe PMC row takes registry from the run without the citation tools (lane *_open) and cite / read from the run
with them (*_openc). Cells for runs that are not complete show their question count.

    .venv/bin/python tomebench/paper_table.py | tee logs/diag/tb_paper_numbers.txt
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import BENCH, DATA, answer, best_log, gold_flags, gold_v3, paired_p, per_question, summarize  # noqa: E402

OUT = os.path.join(BENCH, "..", "tables", "tomebench.tex")
MODELS = [("so", "Claude Sonnet 5.5"), ("ds", "DeepSeek V4.1 Flash"), ("gl", "GLM-5.3"), ("qw", "Qwen3.8 27B"),
          ("go", "gpt-oss-120b"), ("ge", "Gemma 4 26B-A4B")]
BACKENDS = [("fta", "\\ts{} full text"), ("off", "\\ts{} title/abstract"), ("open", "Europe PMC + OpenAlex"),
            ("none", "no tools")]
BIO = set(open(f"{DATA}/cite_bio_ids.txt").read().strip().split(","))
FULL = {"registry": 278, "cite_bio": 100, "cite_arxiv": 100, "read": 300}
DOMAIN = {r["id"]: r["domain"] for line in open(f"{DATA}/read.jsonl") for r in [json.loads(line)]}


def lane(m: str, b: str, task: str) -> str:
    return f"{m}_{b}c" if b == "open" and task != "registry" else f"{m}_{b}"


def cells(m: str, b: str) -> dict:
    """column -> (mean recall or accuracy, mean F1 or None, n), plus "cost" -> $ per question."""
    out, costs = {}, []
    for task in ("registry", "cite", "read"):
        log = best_log(lane(m, b, task), task)
        pq = per_question(log, task) if log else {}
        if not pq:  # not run, or started with no question finished
            continue
        costs.append(summarize(log, task)["cost_q"])
        parts = {"registry": [("registry", pq)], "read": [("read", pq)],
                 "cite": [("cite_bio", {q: v for q, v in pq.items() if q in BIO}),
                          ("cite_arxiv", {q: v for q, v in pq.items() if q not in BIO})]}[task]
        for col, d in parts:
            if d:
                n = len(d)
                out[col] = (sum(v[0] for v in d.values()) / n, sum(v[-1] for v in d.values()) / n if task != "read" else None, n)
    if costs:
        out["cost"] = sum(costs) / len(costs)
    return out


def fmt(x: float) -> str:
    return f"{x:.2f}".lstrip("0") if x < 1 else f"{x:.2f}"


def main():
    rows = {(m, b): cells(m, b) for m, _ in MODELS for b, _ in BACKENDS}
    cols = [("registry", 0), ("registry", 1), ("cite_bio", 0), ("cite_bio", 1), ("cite_arxiv", 0), ("cite_arxiv", 1), ("read", 0)]
    lines = []
    for m, name in MODELS:
        present = [(b, label) for b, label in BACKENDS if rows[(m, b)]]
        best = {c: max((rows[(m, b)][c[0]][c[1]] for b, _ in present if c[0] in rows[(m, b)]), default=None) for c in cols}
        for i, (b, label) in enumerate(present):
            r = rows[(m, b)]
            row = [f"\\multirow{{{len(present)}}}{{*}}{{{name}}}" if i == 0 else "", label]
            for c in cols:
                if c[0] not in r:
                    row.append("--")
                    continue
                v, n = r[c[0]][c[1]], r[c[0]][2]
                s = fmt(v)
                if best[c] is not None and abs(v - best[c]) < 1e-9 and v > 0 and len(present) > 1:
                    s = f"\\textbf{{{s}}}"
                if n < FULL[c[0]] and c[1] == 0:
                    s += f"{{\\scriptsize\\,({n})}}"
                row.append(s)
            row.append(f"{r['cost']:.3f}".lstrip("0") if "cost" in r else "--")
            lines.append(" & ".join(row) + " \\\\")
        lines.append("\\midrule")
    body = "\n".join(lines[:-1])
    tex = f"""% Written by bench/tomebench/paper_table.py; do not edit by hand.
\\begin{{tabular*}}{{\\textwidth}}{{@{{\\extracolsep{{\\fill}}}}l l cc cc cc c r@{{}}}}
\\toprule
 & & \\multicolumn{{2}}{{c}}{{Registry (278)}} & \\multicolumn{{2}}{{c}}{{Cite, biomed. (100)}} & \\multicolumn{{2}}{{c}}{{Cite, arXiv (100)}} & Read (300) & \\\\
\\cmidrule(lr){{3-4}} \\cmidrule(lr){{5-6}} \\cmidrule(lr){{7-8}} \\cmidrule(lr){{9-9}}
Model & Tools & R & F1 & R & F1 & R & F1 & Acc. & \\$/q \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabular*}}
"""
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w").write(tex)
    print(f"wrote {os.path.relpath(OUT, BENCH)}\n")

    # Numbers the text quotes.
    flags, gold = gold_flags(), gold_v3()
    n_text_only = sum(1 for q, d in flags.items() if q in gold for p, a in d.items() if p in gold[q] and not a)
    n_gold = sum(len(v) for v in gold.values())
    print(f"registry gold v3: {len(gold)} questions, {n_gold} papers, {n_text_only} ({n_text_only / n_gold:.0%}) cite the id only "
          f"outside the title and abstract")
    for m, _ in MODELS:
        for b in ("fta", "off", "open"):
            log = best_log(lane(m, b, "registry"), "registry")
            if log:
                s = summarize(log, "registry")
                print(f"  {m}_{b:4} registry recall, id in title/abstract {s['recall_id_in_abstract']:.3f} · only in full text "
                      f"{s['recall_id_in_text_only']:.3f} · no answer {s['no_answer']:.3f} · calls {s['calls']:.1f}")
    print("\nread accuracy by domain (bio / arXiv):")
    for m, _ in MODELS:
        for b in ("fta", "off", "open", "none"):
            log = best_log(lane(m, b, "read"), "read")
            if log:
                pq = per_question(log, "read")
                acc = {d: [v[0] for q, v in pq.items() if DOMAIN[q] == d] for d in ("bio", "arxiv")}
                print("  " + f"{lane(m, b, 'read'):10}" + " · ".join(
                    f"{d} {sum(a) / len(a):.3f} ({len(a)})" for d, a in acc.items() if a))
    print("\nfull text vs Europe PMC and vs title/abstract, same questions (paired sign-flip test):")
    for m, _ in MODELS:
        for other in ("open", "off", "none"):
            for task, sub in (("registry", None), ("cite", BIO), ("cite", "arxiv"), ("read", None)):
                la, lb = best_log(f"{m}_fta", task), best_log(lane(m, other, task), task)
                if not (la and lb):
                    continue
                pa, pb = per_question(la, task), per_question(lb, task)
                qs = sorted(q for q in set(pa) & set(pb) if sub is None or (q in BIO) == (sub is BIO))
                if not qs:
                    continue
                i = 0 if task == "read" else 2
                a, b = [pa[q][i] for q in qs], [pb[q][i] for q in qs]
                name = task if sub is None else f"cite_{'bio' if sub is BIO else 'arxiv'}"
                print(f"  {m} fta vs {other:4} {name:10} n={len(qs):3} {sum(a) / len(qs):.3f} vs {sum(b) / len(qs):.3f} "
                      f"({'acc' if i == 0 else 'F1'}) p={paired_p(a, b):.4f}")

    print("\nDeepSeek with full-text search, all tools (ds_fta) vs: search only, search + get_paper + get_full_text, "
          "record lookup on the corrected links, two repeat runs (same questions, paired sign-flip test):")
    runs = [("ds_fta_abl_search", t) for t in ("registry", "cite", "read")] + [("ds_fta_abl_sft", t) for t in ("registry", "cite", "read")]
    runs += [("ds_fta_rec", "registry"), ("ds_fta_r2", "registry"), ("ds_fta_r3", "registry")]
    for other, task in runs:
        la, lb = best_log("ds_fta", task), best_log(other, task)
        if not (la and lb):
            continue
        pa, pb = per_question(la, task), per_question(lb, task)
        qs = sorted(set(pa) & set(pb))
        i = 0 if task == "read" else 2
        a, b = [pa[q][i] for q in qs], [pb[q][i] for q in qs]
        s = summarize(lb, task)
        extra = "" if task == "read" else (f" · recall {sum(pb[q][0] for q in qs) / len(qs):.3f} vs {sum(pa[q][0] for q in qs) / len(qs):.3f}"
                                           f" · no answer {s['no_answer']:.3f}")
        print(f"  {other:18} {task:8} n={len(qs):3} {sum(b) / len(qs):.3f} vs {sum(a) / len(qs):.3f} ({'acc' if i == 0 else 'F1'}) "
              f"p={paired_p(a, b):.4f}{extra} · calls {s['calls']:.1f} · $/q {s['cost_q']:.4f}")
    reps = [per_question(best_log(la, "registry"), "registry") for la in ("ds_fta", "ds_fta_r2", "ds_fta_r3")]
    qs = sorted(set.intersection(*(set(r) for r in reps)))
    f1s = [sum(r[q][2] for q in qs) / len(qs) for r in reps]
    same = sum(1 for q in qs if max(r[q][2] for r in reps) - min(r[q][2] for r in reps) < 1e-9)
    print(f"  DeepSeek registry F1 over 3 runs, n={len(qs)}: {' / '.join(f'{f:.3f}' for f in f1s)} · mean {np.mean(f1s):.3f} "
          f"· sd {np.std(f1s, ddof=1):.3f} · questions with the same F1 in all three {same} ({same / len(qs):.0%})")

    print("\ngpt-oss on cite questions: questions with a citations call, and with no answer:")
    for la in ("go_fta", "go_openc"):
        log = best_log(la, "cite")
        cit = sum(any(e.event == "tool" and e.function == "citations" for e in x.events) for x in log.samples)
        none = sum(1 for x in log.samples if not x.error and x.scores and not answer(x))
        print(f"  {la:9} n={len(log.samples)} · citations called on {cit} · no answer {none}")


if __name__ == "__main__":
    main()
