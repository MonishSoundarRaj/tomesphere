"""Results tables for the benchmark from logs/tb: one row per run configuration (lane), one column group per question
family, plus cost per question and, for registry questions, recall on answers whose identifier is or is not in the
paper's title or abstract. Partial runs are reported with their sample count. Registry runs are rescored against
gold v3 (tomebench/gold_v3.py): gold v2 (tomebench/gold_v2.py), which adds the papers whose text cites the record but the
links table missed, without the papers that only contain a string shaped like the PDB id ("cluster 1and 2"); the 22
PDB questions left with no citing paper are dropped (278 registry questions).
Registry and cite precision count only submitted papers that are in the collection (dated in the window): the
questions ask for papers in the collection, and a back end over another corpus (Europe PMC) also returns real
papers the collection does not hold, which the gold cannot contain. Recall is unaffected.
Same-question comparisons give a two-sided p-value from a paired sign-flip permutation test (10,000 draws, seed 0).

    .venv/bin/python tomebench/report.py | tee logs/diag/tb_report.md
"""
import glob
import json
import os
import re
import sys
from collections import defaultdict
from types import SimpleNamespace

import numpy as np

from inspect_ai.log import read_eval_log

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tasks import ids, to_release  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
DATA = os.path.join(BENCH, "data", "tomebench")
PRICE = {"deepseek-v4.1-flash-1017": (0.30, 1.20), "gpt-oss-120b": (0.35, 0.75), "gemma-4-26b-a4b-it": (0.10, 0.30),
         "qwen3.8-27b": (0.45, 3.20), "glm-5.3": (1.40, 4.40),
         "claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0)}  # USD per million input / output tokens:
# Workers AI list prices (2026-11-22), Claude API list prices
# Workers AI bill / the estimate above from the logs' token counts, Nov 1-24 2026 (tomebench/cf_usage.py): GLM's bill is
# 2.41x the estimate (its 404M cached input tokens look billed); DeepSeek, Gemma and gpt-oss are within 10% (runs still
# going then); Qwen's runs were still going, recheck when they finish.
BILLED = {"glm-5.3": 2.41}
LANES = ["so_fta", "so_open", "so_openc", "so_none", "ha_fta", "ds_fta", "ds_open", "ds_openc", "gl_fta", "gl_open", "gl_openc", "go_fta", "go_open", "go_openc", "ge_fta",
         "ge_open", "ge_openc", "qw_fta", "qw_open", "qw_openc", "ds_fta_rec", "ds_fta_abl_search", "ds_fta_abl_sft",
         "ds_fta_r2", "ds_fta_r3", "gl_off", "ds_off", "qw_off", "go_off", "ge_off", "ds_none", "qw_none", "go_none", "ge_none", "ds_rec", "ds_hosted", "ds_s2",
         "ds_abl_search", "ds_abl_sp", "ds_abl_sft"]
LABEL = {"so": "Claude Sonnet 5.5", "ha": "Claude Haiku 5.5", "gl": "GLM-5.3", "ds": "DeepSeek V4.1 Flash", "qw": "Qwen3.8 27B", "go": "gpt-oss-120b", "ge": "Gemma 4 26B"}
SETTING = {"fta": "full-text search", "fta_rec": "full-text search + record lookup (corrected links)",
           "fta_abl_search": "full-text, search only", "fta_abl_sft": "full-text, search + paper + full text",
           "fta_r2": "full-text search (repeat 2)", "fta_r3": "full-text search (repeat 3)",
           "off": "title/abstract search", "none": "no tools", "rec": "offline + record lookup", "hosted": "hosted Tomesphere",
           "open": "Europe PMC + OpenAlex", "s2": "Semantic Scholar API (free key)", "openc": "Europe PMC + OpenAlex, with citations", "abl_search": "search only", "abl_sp": "search + get_paper",
           "abl_sft": "search + paper + full text"}


def best_log(lane: str, task: str):
    """The run for (lane, task): its log, or, for a run split into chunks of questions (the Claude runs,
    tomebench/sonnet_tools.sh), the samples of all its logs, keeping the newest answer to each question."""
    paths = sorted(glob.glob(f"{BENCH}/logs/tb/{lane}/*_{task}_*.eval"), reverse=True)  # names start with the time
    if len(paths) <= 1:
        return read_eval_log(paths[0]) if paths else None
    kept = {}
    for p in paths:
        for x in read_eval_log(p).samples or []:
            if x.id not in kept or (kept[x.id].error and not x.error):
                kept[x.id] = x
    return SimpleNamespace(samples=list(kept.values()))


PID = re.compile(r'"paper_id"\s*:\s*"([^"]+)"')


def answer(x) -> str:
    """The sample's submitted ids, comma-separated. An answer that was not valid JSON was scored as no answer
    (tome_agent._parse_answer before 2026-11-24); its ids are taken from the submitted message, for every run alike
    (tomebench/parse_audit.py)."""
    a = next(iter(x.scores.values())).answer
    if a or not x.messages or x.messages[-1].role != "assistant":
        return a or ""
    return ",".join(list(dict.fromkeys(to_release(p) for p in PID.findall(x.messages[-1].text or "")))[:100])


def paired_p(a: list, b: list, draws: int = 10000) -> float:
    """Two-sided p-value of a paired sign-flip permutation test on the mean of a - b."""
    d = np.array(a, dtype=float) - np.array(b, dtype=float)
    signs = np.random.default_rng(0).choice([-1.0, 1.0], size=(draws, len(d)))
    return float((np.abs(signs @ d) >= abs(d.sum()) - 1e-9).sum() + 1) / (draws + 1)


def gold_v3() -> dict:
    """registry question id -> gold v3 (tomebench/gold_v3.py); the dropped questions are absent."""
    return json.load(open(f"{DATA}/registry_gold_v3.json"))


def cite_gold() -> dict:
    return {r["id"]: r["gold"] for line in open(f"{DATA}/cite.jsonl") for r in [json.loads(line)]}


_coll = None


def collection() -> set:
    """Release ids of the papers dated in the window."""
    global _coll
    if _coll is None:
        _coll = set(ids().values())
    return _coll


def gold_flags() -> dict:
    """registry question id -> {gold v2 paper: identifier in title or abstract} (a superset of the v3 papers)."""
    path = f"{DATA}/registry_gold_flags_v2.json"
    if os.path.exists(path):
        return json.load(open(path))
    import duckdb
    con = duckdb.connect()
    gold = json.load(open(f"{DATA}/registry_gold_v2.json"))
    pairs = [(r["id"], r["record_id"].upper(), pid) for line in open(f"{DATA}/registry.jsonl")
             for r in [json.loads(line)] for pid in gold[r["id"]]]
    con.execute("create table g(qid varchar, rec varchar, pid varchar)")
    con.executemany("insert into g values (?, ?, ?)", pairs)
    papers = f"read_parquet('{os.path.abspath(os.path.join(BENCH, '../../release/dist'))}/papers/*.parquet')"
    out = defaultdict(dict)
    for qid, pid, flag in con.execute(f"select g.qid, g.pid, contains(upper(coalesce(p.title,'') || ' ' || "
                                      f"coalesce(p.abstract,'')), g.rec) from g join {papers} p on p.id = g.pid").fetchall():
        out[qid][pid] = bool(flag)
    json.dump(out, open(path, "w"))
    return out


def per_question(log, task: str) -> dict:
    """question id -> (recall, precision, F1) for registry/cite (as in summarize), or (accuracy,) for read."""
    out = {}
    gold = gold_v3() if task == "registry" else cite_gold() if task == "cite" else None
    for x in log.samples or []:
        if x.error or not x.scores or (task == "registry" and x.id not in gold):
            continue
        sc = next(iter(x.scores.values()))
        if task == "read":
            out[x.id] = (sc.value["accuracy"],)
            continue
        g = set(gold[x.id])
        got = [a for a in dict.fromkeys(to_release(a) for a in answer(x).split(",") if a) if a in collection()]
        hit = len(g & set(got))
        r, p = hit / len(g), (hit / len(got) if got else 0.0)
        out[x.id] = (r, p, 2 * p * r / (p + r) if p + r else 0.0)
    return out


PAIRS = [("so_fta", "so_open", "registry"), ("so_fta", "so_openc", "cite"), ("so_fta", "so_openc", "read"),
         *[("so_fta", "so_none", t) for t in ("registry", "cite", "read")],
         *[(f"{m}_fta", f"{m}_open", "registry") for m in ("go", "ge", "qw")],
         *[(f"{m}_fta", f"{m}_openc", t) for m in ("go", "ge", "qw") for t in ("cite", "read")],
         ("ds_fta", "ds_open", "registry"), ("gl_fta", "gl_open", "registry"), ("ds_fta", "ds_openc", "cite"),
         ("gl_fta", "gl_openc", "cite"), ("ds_fta", "ds_openc", "read"), ("ds_fta", "ds_off", "registry"),
         ("gl_fta", "gl_off", "registry"), ("ds_fta", "ds_off", "cite"),
         *[(f"{m}_fta", f"{m}_none", "read") for m in ("ds", "go", "ge", "qw")]]


def summarize(log, task: str) -> dict:
    s = log.samples or []
    if task == "registry":
        kept = gold_v3()
        s = [x for x in s if x.id in kept]
    ok = [x for x in s if not x.error and x.scores]
    vals = [next(iter(x.scores.values())).value for x in ok]
    if task in ("registry", "cite"):  # rescore: gold v2 for registry; precision over papers in the collection
        gold = gold_v3() if task == "registry" else cite_gold()
        coll = collection()
        vals = []
        for x in ok:
            g = set(gold[x.id])
            got = list(dict.fromkeys(to_release(a) for a in answer(x).split(",") if a))
            got_in = [a for a in got if a in coll]
            hit = len(g & set(got_in))
            r, p = hit / len(g), (hit / len(got_in) if got_in else 0.0)
            vals.append({"recall": r, "precision": p, "f1": 2 * p * r / (p + r) if p + r else 0.0, "all_found": float(hit == len(g)),
                         "outside": len(got) - len(got_in)})
    cost = 0.0
    for x in s:
        for m, u in (x.model_usage or {}).items():
            pin, pout = PRICE.get(m.split("/")[-1], (0, 0))
            cost += (u.input_tokens * pin + u.output_tokens * pout) / 1e6 * BILLED.get(m.split("/")[-1], 1.0)  # cached input is not billed (checked against cf_usage.py, 2026-11-22)
            if m.split("/")[-1].startswith("claude"):  # Claude API: cache writes 1.25x, cache reads 0.1x the input price
                cost += ((u.input_tokens_cache_write or 0) * 1.25 + (u.input_tokens_cache_read or 0) * 0.1) * pin / 1e6
    out = {"n": len(ok), "errors": len(s) - len(ok), "cost_q": cost / max(1, len(s)),
           "calls": sum(x.metadata.get("tome_calls", 0) for x in ok) / max(1, len(ok))}
    if task == "read":
        out["acc"] = sum(v["accuracy"] for v in vals) / max(1, len(vals))
        out["answered"] = sum(v["answered"] for v in vals) / max(1, len(vals))
    else:
        for k in ("recall", "precision", "f1", "all_found"):
            out[k] = sum(v[k] for v in vals) / max(1, len(vals))
        out["no_answer"] = sum(1 for x in ok if not answer(x)) / max(1, len(ok))
    if task == "registry":
        flags, gold = gold_flags(), gold_v3()
        found = defaultdict(lambda: [0, 0])  # in_abstract -> [found, total]
        for x in ok:
            got = {to_release(a) for a in answer(x).split(",") if a}
            for pid, in_abs in flags.get(x.id, {}).items():
                if pid not in gold[x.id]:
                    continue
                found[in_abs][1] += 1
                found[in_abs][0] += pid in got
        out["recall_id_in_abstract"] = found[True][0] / max(1, found[True][1])
        out["recall_id_in_text_only"] = found[False][0] / max(1, found[False][1])
    return out


def main():
    rows = {}
    for lane in LANES:
        for task in ("registry", "cite", "read"):
            log = best_log(lane, task)
            if log:
                rows[(lane, task)] = summarize(log, task)
    print("| Model | Setting | Registry R / F1 (n) | Cite R / F1 (n) | Read acc. (n) | $/question |")
    print("|---|---|---|---|---|---|")
    for lane in LANES:
        cells, costs = [], []
        for task in ("registry", "cite", "read"):
            r = rows.get((lane, task))
            if not r:
                cells.append("")
                continue
            costs.append(r["cost_q"])
            cells.append(f"{r['acc']:.3f} ({r['n']})" if task == "read" else f"{r['recall']:.3f} / {r['f1']:.3f} ({r['n']})")
        if any(cells):
            m, setting = lane.split("_", 1)
            print(f"| {LABEL[m]} | {SETTING[setting]} | " + " | ".join(cells) + f" | {sum(costs) / max(1, len(costs)):.3f} |")
    print("\nRegistry recall by where the identifier appears (title/abstract vs full text only):")
    for lane in LANES:
        r = rows.get((lane, "registry"))
        if r:
            print(f"  {lane:14} in abstract {r['recall_id_in_abstract']:.3f} · full text only {r['recall_id_in_text_only']:.3f} "
                  f"· all found {r['all_found']:.3f} · no answer {r['no_answer']:.3f} · calls {r['calls']:.1f} · errors {r['errors']}")
    print("\nCite / read details:")
    for lane in LANES:
        for task in ("cite", "read"):
            r = rows.get((lane, task))
            if r:
                extra = f"answered {r['answered']:.3f}" if task == "read" else f"precision {r['precision']:.3f} · all found {r['all_found']:.3f} · no answer {r['no_answer']:.3f}"
                print(f"  {lane:14} {task:5} {extra} · calls {r['calls']:.1f} · errors {r['errors']} · ${r['cost_q']:.4f}/q")
    print("\nSame questions (both runs answered them), A vs B:")
    for a, b, task in PAIRS:
        la, lb = best_log(a, task), best_log(b, task)
        if not (la and lb):
            continue
        pa, pb = per_question(la, task), per_question(lb, task)
        qs = sorted(set(pa) & set(pb))
        if not qs:
            continue
        mean = lambda d, i: sum(d[q][i] for q in qs) / len(qs)
        p = lambda i: paired_p([pa[q][i] for q in qs], [pb[q][i] for q in qs])
        if task == "read":
            print(f"  {task:8} n={len(qs):3} {a} acc {mean(pa, 0):.3f} | {b} acc {mean(pb, 0):.3f} | p {p(0):.4f}")
        else:
            print(f"  {task:8} n={len(qs):3} {a} R/P/F1 {mean(pa, 0):.3f}/{mean(pa, 1):.3f}/{mean(pa, 2):.3f} | "
                  f"{b} R/P/F1 {mean(pb, 0):.3f}/{mean(pb, 1):.3f}/{mean(pb, 2):.3f} | p(R) {p(0):.4f} p(F1) {p(2):.4f}")


if __name__ == "__main__":
    main()
