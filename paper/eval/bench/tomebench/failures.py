"""Why agents miss: each question of a run sorted into one outcome, from the same logs and scoring as report.py.

  registry  all found · no answer (out of turns, out of tokens, stopped without submitting, submitted none) · the record's
            identifier never in a tool call (the agent did not pin down the record) · identifier searched, some
            citing papers missed
  cite      all found · no answer (as above) · neither citations nor references called · some papers missed
  read      correct · the source paper never opened (get_paper / get_full_text on its id) · opened, answered
            "Insufficient information" · opened, chose a wrong option

    .venv/bin/python tomebench/failures.py | tee logs/diag/tb_failures.txt
Also writes ../tables/failures.tex: the registry outcomes with full-text search and with Europe PMC, for the paper.
"""
import json
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from report import DATA, answer, best_log, gold_v3, per_question, to_release  # noqa: E402

MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
NAMES = {"so": "Claude Sonnet 5.5", "ds": "DeepSeek V4.1 Flash", "gl": "GLM-5.3", "qw": "Qwen3.8 27B",
         "go": "gpt-oss-120b", "ge": "Gemma 4 26B-A4B"}
OUT = os.path.join(os.path.dirname(DATA), "..", "..", "tables", "failures.tex")
LANES = {"registry": ("fta", "open"), "cite": ("fta", "openc"), "read": ("fta", "openc")}
QS = {f: {r["id"]: r for line in open(f"{DATA}/{f}.jsonl") for r in [json.loads(line)]} for f in ("registry", "cite", "read")}
CHOICE = re.compile(r'"answer"\s*:\s*"([A-Z])"')


def calls(x):
    return [e for e in x.events if e.event == "tool"]


def outcome(task: str, x, score) -> str:
    q = QS[task][x.id]
    if task == "read":
        if score[0] == 1:
            return "correct"
        opened = any(e.function in ("get_paper", "get_full_text") and to_release(str((e.arguments or {}).get("id", ""))) in q["gold"]
                     for e in calls(x))
        if not opened:
            return "paper never opened"
        m = CHOICE.findall(x.output.completion or "") if x.output else []
        none = chr(ord("A") + [o.lower().startswith("insufficient information") for o in q["options"]].index(True))
        return "opened, said insufficient" if m and m[-1] == none else "opened, wrong option"
    if score[0] == 1:
        return "all found"
    if not answer(x):  # agent.py catches its own message limit (70), so a run that hit it has no submit call
        if any(e.function == "submit" for e in calls(x)):
            return "no answer, submitted none"
        # the limit Inspect recorded decides (run_eval.sh --token-limit 1000000, agent.py's 70 messages): Workers AI
        # under-reports token usage, so a sum of model_usage missed most runs that hit the token limit
        limit = next((e.type for e in x.events if e.event == "sample_limit"), None)
        if limit == "token":
            return "no answer, out of tokens"
        return "no answer, out of turns" if limit == "message" or len(x.messages) >= 68 else "no answer, stopped"
    if task == "registry":
        rid = q["record_id"].upper()
        used = any(rid in json.dumps(e.arguments or {}).upper() for e in calls(x))
        return "id searched, papers missed" if used else "record not pinned down"
    return "papers missed" if any(e.function in ("citations", "references") for e in calls(x)) else "no citation tool used"


def main():
    for task, backends in LANES.items():
        print(f"\n{task}: share of questions per outcome")
        rows = {}
        for m in MODELS:
            for b in backends:
                log = best_log(f"{m}_{b}", task)
                pq = per_question(log, task) if log else {}
                if not pq:
                    continue
                keep = gold_v3() if task == "registry" else QS[task]
                c = Counter(outcome(task, x, pq[x.id]) for x in log.samples if x.id in pq and x.id in keep)
                rows[f"{m}_{b}"] = (sum(c.values()), c)
        cols = sorted({k for _, c in rows.values() for k in c}, key=lambda k: -sum(c[k] for _, c in rows.values()))
        print(f"  {'run':10} {'n':>4}  " + "  ".join(f"{k[:26]:>26}" for k in cols))
        for lane, (n, c) in rows.items():
            print(f"  {lane:10} {n:>4}  " + "  ".join(f"{c[k] / n:>26.2f}" for k in cols))
        if task == "registry":
            write_table(rows)


def write_table(rows):
    lines = []
    for m in MODELS:
        for i, b in enumerate(("fta", "open")):
            n, c = rows[f"{m}_{b}"]
            none = sum(v for k, v in c.items() if k.startswith("no answer"))
            cells = [c["all found"], c["record not pinned down"], c["id searched, papers missed"], none]
            lines.append(" & ".join([f"\\multirow{{2}}{{*}}{{{NAMES[m]}}}" if i == 0 else "",
                                     "\\ts{}" if b == "fta" else "Europe PMC"]
                                    + [f"{v / n:.2f}".lstrip("0") for v in cells]) + " \\\\")
        lines.append("\\midrule")
    body = "\n".join(lines[:-1])
    open(OUT, "w").write(f"""% Written by bench/tomebench/failures.py; do not edit by hand.
\\begin{{tabular*}}{{\\columnwidth}}{{@{{\\extracolsep{{\\fill}}}}l l r r r r@{{}}}}
\\toprule
Model & Tools & All & Record & Citers & No \\\\
 & & found & missed & missed & answer \\\\
\\midrule
{body}
\\bottomrule
\\end{{tabular*}}
""")
    print(f"wrote {os.path.relpath(OUT)}")


if __name__ == "__main__":
    main()
