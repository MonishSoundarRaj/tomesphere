"""The gold sets checked against sources outside our pipeline (written 2026-12-01). Reviewers asked whether gold
built from the snapshot's own links and citation graph scores other tool sets' true answers as wrong. Independent
sets, kept to window papers of the collection (the scorer ignores other papers):
  registry  Europe PMC's own accession tagger (ACCESSION_ID, trials and PDB) and, for trial ids, its full-text index
            searched for the id; dates widened by 60 days on each side, membership decided by our window
  cite      the papers on both cited papers' citation lists at Europe PMC (biomedical) and at OpenAlex (arXiv; one of
            our graph's sources, so independent only of our reference parsing)
Per family: how much of the independent set the gold holds, how much of the gold it confirms, and how many of the
pooled submissions of every run that the gold scored wrong it confirms. Then RQ1 rescored with the gold plus the
confirmed submissions (pooling, as in TREC), and with the gold plus the whole independent set.

    .venv/bin/python -u tomebench/adjudicate.py | tee logs/diag/adjudicate.txt
"""
import glob
import json
import os
import sys
import threading
import time
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import httpx

warnings.filterwarnings("ignore")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from inspect_ai.log import read_eval_log  # noqa: E402
from paper_table import BIO, lane  # noqa: E402
from report import BENCH, DATA, answer, best_log, collection, gold_v3, paired_p  # noqa: E402
from tasks import to_release  # noqa: E402

EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
S2 = "https://api.semanticscholar.org/graph/v1"
OPENALEX = "https://api.openalex.org"
CANARY = 'ACCESSION_ID:"NCT04792463" AND FIRST_PDATE:[2025-11-01 TO 2026-07-28]'  # two window papers
OA_KEY = os.environ.get("OPENALEX_API_KEY", "")
CACHE = f"{BENCH}/logs/diag/adjudicate_cache.json"
OUT = f"{BENCH}/logs/diag/adjudicate.json"
MODELS = ["so", "ds", "gl", "qw", "go", "ge"]
cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
http = httpx.Client(timeout=120, headers={"User-Agent": "tomesphere-bench (gold check)"})
S2_KEY = os.environ.get("S2_API_KEY", "")
lock, s2_lock = threading.Lock(), threading.Lock()  # four questions at a time; Semantic Scholar one call at a time


def get(url: str, params: dict, headers: dict | None = None, pause: float = 0.0, tries: int = 6, wait: float = 1.0):
    for attempt in range(tries):
        try:
            r = http.get(url, params=params, headers=headers or {})
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        time.sleep(pause)
        if r.status_code == 200:
            return r.json()
        if r.status_code in (400, 404):
            return None
        time.sleep(min(2 ** attempt * wait, 120))
    raise RuntimeError(f"{url} {params}: no answer")


def epmc(url: str, params: dict) -> dict:
    """A Europe PMC answer that says how many hits it has. On 2026-12-01 Europe PMC, slow under load, answered 215 of
    278 accession searches with no results at all; the same searches found papers when repeated."""
    for attempt in range(8):
        d = get(url, params)
        if d is not None and "hitCount" in d:
            return d
        time.sleep(min(2 ** attempt * 2, 120))
    raise RuntimeError(f"{url} {params}: no hit count")


def cached(key: str, fn):
    if key not in cache:
        value = fn()
        with lock:
            cache[key] = value
            if len(cache) % 25 == 0:
                json.dump(cache, open(CACHE, "w"))
    return cache[key]


def release(pmcid=None, pmid=None, doi=None, arxiv=None) -> str | None:
    for raw in (pmcid and ("PMC" + str(pmcid).removeprefix("PMC")), arxiv, pmid and f"pmid:{pmid}", doi):
        if raw and (r := to_release(raw)) in collection():
            return r
    return None


def epmc_search(query: str) -> list:
    out, cursor = [], "*"
    while True:
        params = {"query": query, "format": "json", "resultType": "lite", "pageSize": 1000, "cursorMark": cursor}
        d = epmc(f"{EPMC}/search", params)
        if cursor == "*" and not d["hitCount"]:
            # Asked four at a time on 2026-12-01, Europe PMC answered every accession search with zero hits, and the
            # same searches found papers one at a time. A zero counts only if a search known to have hits finds them.
            for _ in range(10):
                if epmc(f"{EPMC}/search", {"query": CANARY, "format": "json", "resultType": "lite", "pageSize": 1})["hitCount"]:
                    break
                time.sleep(30)
            else:
                raise RuntimeError("Europe PMC answers zero hits to every search")
            d = epmc(f"{EPMC}/search", params)
        rows = ((d or {}).get("resultList") or {}).get("result") or []
        out += [release(r.get("pmcid"), r.get("pmid"), r.get("doi")) for r in rows]
        if len(rows) < 1000 or not d.get("nextCursorMark") or d["nextCursorMark"] == cursor:
            return sorted({x for x in out if x})
        cursor = d["nextCursorMark"]


def widen(window: list) -> str:
    lo, hi = window
    y0, m0 = int(lo[:4]), int(lo[5:7]) - 2
    y1, m1 = int(hi[:4]), int(hi[5:7]) + 2
    lo = f"{y0 + (m0 - 1) // 12}-{(m0 - 1) % 12 + 1:02d}-01"
    hi = f"{y1 + (m1 - 1) // 12}-{(m1 - 1) % 12 + 1:02d}-28"
    return f"FIRST_PDATE:[{lo} TO {hi}]"


def registry_sets(q: dict) -> dict:
    rid, dates = q["record_id"], widen(q["window"])
    typ = " AND ACCESSION_TYPE:pdb" if q["kind"] == "pdb" else ""
    acc = cached(f"acc|{rid}", lambda: epmc_search(f'ACCESSION_ID:"{rid.lower() if typ else rid}"{typ} AND {dates}'))
    text = cached(f"txt|{rid}", lambda: epmc_search(f'"{rid}" AND {dates}')) if q["kind"] == "clinicaltrials" else []
    return {"accession": acc, "full_text": text}


def epmc_record(pmcid: str) -> dict:
    d = epmc(f"{EPMC}/search", {"query": f"PMCID:{pmcid}", "format": "json", "resultType": "lite", "pageSize": 1})
    r = (((d or {}).get("resultList") or {}).get("result") or [{}])[0]
    return {k: r.get(k) for k in ("source", "id", "pmid", "doi")}


def epmc_citers(pmcid: str) -> list:
    rec = cached(f"rec|{pmcid}", lambda: epmc_record(pmcid))
    if not rec.get("id"):
        return []
    out, page = [], 1
    while True:
        d = epmc(f"{EPMC}/{rec['source']}/{rec['id']}/citations", {"format": "json", "pageSize": 1000, "page": page})
        rows = (((d or {}).get("citationList") or {}).get("citation")) or []
        out += [release(pmid=c["id"]) if c.get("source") == "MED" else release(pmcid=c["id"]) if
                str(c.get("id", "")).startswith("PMC") else None for c in rows]
        if len(rows) < 1000:
            return sorted({x for x in out if x})
        page += 1


def s2_citers(pid: str) -> list:
    if pid.startswith("PMC"):
        rec = cached(f"rec|{pid}", lambda: epmc_record(pid))
        key = f"PMID:{rec['pmid']}" if rec.get("pmid") else f"DOI:{rec['doi']}" if rec.get("doi") else None
    else:
        key = f"ARXIV:{pid}"
    if not key:
        return []
    out, offset = [], 0
    while offset < 10000:
        with s2_lock:
            # the key's limit is 1 call a second, and Semantic Scholar refused even that on 2026-12-01
            d = get(f"{S2}/paper/{key}/citations", {"fields": "externalIds", "limit": 1000, "offset": offset},
                    {"x-api-key": S2_KEY}, pause=3.0, tries=10, wait=8.0)
        rows = (d or {}).get("data") or []
        for c in rows:
            e = (c.get("citingPaper") or {}).get("externalIds") or {}
            out.append(release(e.get("PubMedCentral"), e.get("PubMed"), e.get("DOI"), e.get("ArXiv")))
        if not (d or {}).get("next"):
            break
        offset = d["next"]
    return sorted({x for x in out if x})


def oa_citers(pid: str) -> list:
    """OpenAlex's citers of a paper. OpenAlex is one source of our citation graph, so for arXiv this check is
    independent only of our reference parsing; Semantic Scholar refused our key all of 2026-12-01."""
    key = f"pmcid:{pid}" if pid.startswith("PMC") else f"doi:10.48550/arXiv.{pid}"
    w = get(f"{OPENALEX}/works/{key}", {"select": "id", "api_key": OA_KEY})
    if not w:
        return []
    out, cursor = [], "*"
    while cursor:
        d = get(f"{OPENALEX}/works", {"filter": f"cites:{w['id'].rsplit('/', 1)[-1]}", "per-page": 200,
                                      "cursor": cursor, "select": "ids,doi", "api_key": OA_KEY})
        for r in (d or {}).get("results", []):
            ids, doi = r.get("ids") or {}, (r.get("doi") or "").replace("https://doi.org/", "")
            arx = doi.lower().split("arxiv.", 1)[1] if "10.48550/arxiv." in doi.lower() else None
            out.append(release((ids.get("pmcid") or "").rsplit("/", 1)[-1] or None,
                               (ids.get("pmid") or "").rsplit("/", 1)[-1] or None, doi or None, arx))
        cursor = ((d or {}).get("meta") or {}).get("next_cursor")
    return sorted({x for x in out if x})


def cite_sets(q: dict) -> dict:
    a, b = q["paper_a"], q["paper_b"]
    if q["domain"] == "bio":
        return {"europe_pmc": sorted(set(cached(f"ep|{a}", lambda: epmc_citers(a))) &
                                     set(cached(f"ep|{b}", lambda: epmc_citers(b))))}
    return {"openalex": sorted(set(cached(f"oa|{a}", lambda: oa_citers(a))) & set(cached(f"oa|{b}", lambda: oa_citers(b))))}


def pooled(task: str, gold: dict) -> dict:
    """question -> {paper the gold scored wrong: the lanes that submitted it}, over every run of the task"""
    out = defaultdict(lambda: defaultdict(set))
    for path in glob.glob(f"{BENCH}/logs/tb/*/*_{task}_*.eval"):
        ln = path.split("/")[-2]
        try:
            samples = read_eval_log(path).samples or []
        except Exception:
            continue
        for x in samples:
            if x.id not in gold or not x.scores:
                continue
            for p in {to_release(a) for a in answer(x).split(",") if a}:
                if p in collection() and p not in gold[x.id]:
                    out[x.id][p].add(ln)
    return out


def f1(log, gold: dict) -> dict:
    out = {}
    for x in log.samples or []:
        if x.error or not x.scores or x.id not in gold:
            continue
        got = [a for a in dict.fromkeys(to_release(a) for a in answer(x).split(",") if a) if a in collection()]
        hit = len(set(gold[x.id]) & set(got))
        r, p = hit / len(gold[x.id]), (hit / len(got) if got else 0.0)
        out[x.id] = 2 * p * r / (p + r) if p + r else 0.0
    return out


def rescore(task: str, golds: dict, keep) -> None:
    for m in MODELS:
        a_log, b_log = best_log(lane(m, "fta", task), task), best_log(lane(m, "open", task), task)
        if not (a_log and b_log):
            continue
        row = []
        for name, g in golds.items():
            a, b = f1(a_log, g), f1(b_log, g)
            qs = [q for q in a if q in b and keep(q)]
            ma, mb = sum(a[q] for q in qs) / len(qs), sum(b[q] for q in qs) / len(qs)
            row.append(f"{name} {ma:.3f} vs {mb:.3f} ({ma - mb:+.3f}, p={paired_p([a[q] for q in qs], [b[q] for q in qs]):.4f})")
        print(f"  {m} n={len(qs)}  " + "   ".join(row))


def report(task: str, qs: list, gold: dict, sets: dict, pool: dict) -> dict:
    srcs = list(next(iter(sets.values())))
    indep = {q: set().union(*(set(sets[q][s]) for s in srcs)) for q in sets}
    n_ind, n_gold = sum(map(len, indep.values())), sum(len(gold[q]) for q in qs)
    held = sum(len(indep[q] & set(gold[q])) for q in qs)
    print(f"{task}: {len(qs)} questions, {n_gold} gold papers, {n_ind} window papers in the independent sets "
          f"({', '.join(f'{s} {sum(len(sets[q][s]) for q in qs)}' for s in srcs)})")
    print(f"  the gold holds {held}/{n_ind} ({held / max(n_ind, 1):.1%}) of the independent sets; the independent "
          f"sets confirm {held}/{n_gold} ({held / n_gold:.1%}) of the gold")
    missed = {q: sorted(indep[q] - set(gold[q])) for q in qs if indep[q] - set(gold[q])}
    print(f"  independent papers the gold lacks: {sum(map(len, missed.values()))} on {len(missed)} questions")
    by_lane, conf_lane = defaultdict(int), defaultdict(int)
    confirmed = {}
    for q in qs:
        for p, lanes in pool.get(q, {}).items():
            ok = p in indep[q]
            if ok:
                confirmed.setdefault(q, []).append(p)
            for ln in lanes:
                by_lane[ln.split("_", 1)[-1]] += 1
                conf_lane[ln.split("_", 1)[-1]] += ok
    n_pool = sum(len(pool.get(q, {})) for q in qs)
    n_conf = sum(map(len, confirmed.values()))
    print(f"  pooled submissions the gold scored wrong: {n_pool} distinct (question, paper) pairs; confirmed by the "
          f"independent sets: {n_conf} ({n_conf / max(n_pool, 1):.1%})")
    for t in sorted(by_lane, key=lambda t: -by_lane[t]):
        if by_lane[t] >= 20:
            print(f"    {t:14} {conf_lane[t]}/{by_lane[t]} of its wrong-scored submissions confirmed "
                  f"({conf_lane[t] / by_lane[t]:.1%})")
    return {"confirmed": confirmed, "missed": missed}


def main():
    reg_q = [json.loads(line) for line in open(f"{DATA}/registry.jsonl")]
    cite_q = [json.loads(line) for line in open(f"{DATA}/cite.jsonl")]
    g_reg = gold_v3()
    g_cite = {q["id"]: q["gold"] for q in cite_q}
    reg_q = [q for q in reg_q if q["id"] in g_reg]
    with ThreadPoolExecutor(1) as pool:  # one question at a time (see epmc_search)
        reg_sets = dict(zip([q["id"] for q in reg_q], pool.map(registry_sets, reg_q)))
        cite_sets_ = dict(zip([q["id"] for q in cite_q], pool.map(cite_sets, cite_q)))
    json.dump(cache, open(CACHE, "w"))
    out = {}
    out["registry"] = report("registry", [q["id"] for q in reg_q], g_reg, reg_sets, pooled("registry", g_reg))
    pool_c = pooled("cite", g_cite)
    for dom in ("bio", "arxiv"):
        qs = [q["id"] for q in cite_q if q["domain"] == dom]
        out[f"cite_{dom}"] = report(f"cite ({dom}{', OpenAlex: not independent of our graph' if dom == 'arxiv' else ''})",
                                    qs, g_cite, {q: cite_sets_[q] for q in qs}, pool_c)
    json.dump({"sets": {"registry": reg_sets, "cite": cite_sets_}, **out}, open(OUT, "w"), indent=1)
    print("\nRQ1 rescored: full-text search vs Europe PMC + OpenAlex, mean F1 (difference, paired p)")
    for task, gold, keys, keep in (("registry", g_reg, ["registry"], lambda q: True),
                                   ("cite", g_cite, ["cite_bio"], lambda q: q in BIO)):
        conf = {q: set(g) | set(c for k in keys for c in out[k]["confirmed"].get(q, [])) for q, g in gold.items()}
        full = {q: set(g) | set(c for k in keys for c in out[k]["missed"].get(q, [])) for q, g in gold.items()}
        print(f" {task}{' (biomedical)' if task == 'cite' else ''}")
        rescore(task, {"gold": gold, "gold+confirmed": conf, "gold+independent": full}, keep)


if __name__ == "__main__":
    main()
