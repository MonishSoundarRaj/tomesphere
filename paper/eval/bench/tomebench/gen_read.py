"""Reading questions: multiple choice about one Jan-May 2026 paper, answerable from its results but not from its
title or abstract, so an agent has to find the paper and read its full text.

A writer model drafts one question from the title, abstract and results section of an openly licensed paper; a
question is kept only if (1) its evidence sentence occurs verbatim in the body, (2) it shares no 6-word run with the
title or abstract, (3) a checker given only the title and abstract does not pick the right answer, and (4) the same
checker given the results section does. Options are shuffled; the last option is always "Insufficient information".

    .venv/bin/python -u tomebench/gen_read.py | tee logs/console/tomebench_gen_read.txt
"""
import json
import random
import re
import threading
from concurrent.futures import ThreadPoolExecutor

from common import OUT, WINDOW, chat, connect, first_json, read_jsonl, write_jsonl

WRITER = CHECKER = "@cf/zai-org/glm-5.3"
WANT = {"bio": 180, "arxiv": 120}
POOL = {"bio": 450, "arxiv": 320}
SEED = 20261122
INSUFF = "Insufficient information to answer the question"
RESULTS = re.compile(r"(?im)^#{2,3}\s*(?:\d+(?:\.\d+)*\.?\s*)?(results|experiments?|experimental results|evaluation|findings|main results|results and discussion)\b.*$")
NEXT2 = re.compile(r"(?m)^##\s")

WRITE_PROMPT = """You write questions for a benchmark that tests whether a research agent can find a recent paper and read its full text.

Title: {title}

Abstract: {abstract}

Results section (excerpt):
{chunk}

Write ONE multiple-choice question about this paper such that:
1. The answer is a specific finding stated in the results excerpt (a number, a named gene, compound, model or dataset, a direction of effect, or a comparison), and it is NOT stated or implied in the title or abstract.
2. The question gives enough context (organism, system, model, dataset, method or topic) for a researcher to find this paper by searching the literature, but it does not copy more than four consecutive words from the title or abstract, and it does not mention the authors, the paper itself, or its year.
3. Only this paper answers it; avoid questions answerable from general knowledge.
4. Give the correct answer and four wrong but plausible options of the same kind (similar units, magnitude or names). Each option has at most 12 words.
5. Copy, verbatim, the one sentence from the results excerpt that states the answer.

Return only JSON: {{"question": "...", "correct": "...", "distractors": ["...", "...", "...", "..."], "evidence": "..."}}
If the excerpt has no suitable finding, return {{"skip": "<reason>"}}."""

CHECK_PROMPT = """Answer the multiple-choice question using ONLY the text below. If the text does not contain the answer, choose "{insuff}".

{context}

Question: {question}
{options}

Return only JSON: {{"answer": "<letter>"}}"""


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%.]+", " ", (s or "").lower())).strip()


def ngrams(s: str, n: int = 6) -> set:
    w = norm(s).split()
    return {" ".join(w[i:i + n]) for i in range(len(w) - n + 1)}


def results_chunk(body: str, cap: int = 14000) -> str | None:
    m = RESULTS.search(body or "")
    if not m:
        return None
    start = m.start()
    nxt = NEXT2.search(body, m.end())
    text = body[start:nxt.start() if nxt and nxt.start() - start > 2500 else start + cap]
    return text[:cap] if len(text) >= 2500 else None


def candidates(con) -> list[dict]:
    rows = []
    bio = con.sql(f"""select f.id, f.source, p.title, coalesce(f.abstract, p.abstract), f.body_md from fulltext f
                      join win using (id) join papers p using (id) join summaries s using (id)
                      where s.paper_type = 'empirical' and f.source in ('pmc', 'biorxiv', 'medrxiv', 'elife')
                        and length(f.body_md) between 15000 and 150000 and length(coalesce(f.abstract, p.abstract)) > 400
                      order by hash(f.id || '{SEED}') limit {POOL['bio'] * 3}""").fetchall()
    cs = con.sql(f"""select f.id, 'arxiv', p.title, coalesce(f.abstract, p.abstract), f.body_md from fulltext_arxiv f
                     join win using (id) join papers p using (id) join summaries s using (id)
                     where s.paper_type in ('empirical', 'method', 'benchmark') and len(list_filter(p.categories, lambda c: c like 'cs.%')) > 0
                       and length(f.body_md) between 15000 and 150000 and length(coalesce(f.abstract, p.abstract)) > 400
                     order by hash(f.id || '{SEED}') limit {POOL['arxiv'] * 3}""").fetchall()
    for dom, rs in (("bio", bio), ("arxiv", cs)):
        k = 0
        for pid, src, title, abstract, body in rs:
            chunk = results_chunk(body)
            if chunk and k < POOL[dom]:
                rows.append({"paper": pid, "source": src, "domain": dom, "title": title, "abstract": abstract,
                             "chunk": chunk, "body_norm": norm(body)})
                k += 1
        print(f"{dom}: {k} candidate papers with a results section (of {len(rs)} sampled)", flush=True)
    return rows


def check(context: str, q: dict) -> str:
    letters = "ABCDEF"
    opts = "\n".join(f"{letters[i]}. {o}" for i, o in enumerate(q["options"]))
    reply = chat(CHECKER, [{"role": "user", "content": CHECK_PROMPT.format(insuff=INSUFF, context=context, question=q["question"], options=opts)}],
                 max_tokens=3000, temperature=0.0, reasoning_effort="low")
    a = (first_json(reply) or {}).get("answer", "")
    return str(a).strip()[:1].upper()


def make(c: dict) -> dict:
    reply = chat(WRITER, [{"role": "user", "content": WRITE_PROMPT.format(title=c["title"], abstract=c["abstract"], chunk=c["chunk"])}],
                 max_tokens=16000, temperature=0.3, reasoning_effort="medium")  # medium reasoning often takes ~8K tokens
    d = first_json(reply) or {}
    out = {"paper": c["paper"], "domain": c["domain"], "source": c["source"]}
    if d.get("skip") or not all(d.get(k) for k in ("question", "correct", "distractors", "evidence")) or len(d["distractors"]) < 4:
        return out | {"status": "skip", "why": str(d.get("skip") or "bad writer output")[:200]}
    if norm(d["evidence"]) not in c["body_norm"]:
        return out | {"status": "reject", "why": "evidence not verbatim in body"}
    tit_abs = ngrams(c["title"]) | ngrams(c["abstract"])
    if ngrams(d["question"]) & tit_abs:
        return out | {"status": "reject", "why": "question copies title/abstract"}
    if len(norm(d["correct"])) > 3 and norm(d["correct"]) in norm(c["abstract"]):
        return out | {"status": "reject", "why": "answer string in abstract"}
    opts = [d["correct"]] + list(d["distractors"][:4])
    random.Random(c["paper"]).shuffle(opts)
    q = {"question": d["question"].strip(), "options": opts + [INSUFF]}
    target = "ABCDEF"[opts.index(d["correct"])]
    a_abs = check(f"Title: {c['title']}\n\nAbstract: {c['abstract']}", q)
    if a_abs == target:
        return out | {"status": "reject", "why": "answerable from title and abstract"}
    a_full = check(f"Title: {c['title']}\n\n{c['chunk']}", q)
    if a_full != target:
        return out | {"status": "reject", "why": f"checker with results picked {a_full or '?'} not {target}"}
    return out | {"status": "ok", "question": q["question"], "options": q["options"], "target": target,
                  "evidence": d["evidence"].strip(), "abstract_check": a_abs, "title": c["title"]}


def main():
    con = connect()
    cands = candidates(con)
    # resume; drafts cut off by the token limit ("bad writer output") are tried again
    done = {r["paper"]: r for r in read_jsonl(f"{OUT}/read_raw.jsonl") if r.get("why") != "bad writer output"}
    lock = threading.Lock()
    raw = open(f"{OUT}/read_raw.jsonl", "a")
    kept = {"bio": sum(1 for r in done.values() if r["status"] == "ok" and r["domain"] == "bio"),
            "arxiv": sum(1 for r in done.values() if r["status"] == "ok" and r["domain"] == "arxiv")}

    def work(c):
        if c["paper"] in done or kept[c["domain"]] >= WANT[c["domain"]]:
            return
        r = make(c)
        with lock:
            raw.write(json.dumps(r, ensure_ascii=False) + "\n")
            raw.flush()
            done[c["paper"]] = r
            if r["status"] == "ok":
                kept[r["domain"]] += 1
            n = len(done)
            if n % 20 == 0:
                print(f"{n} drafted; kept {kept}", flush=True)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(work, cands))
    raw.close()
    ok = [r for r in done.values() if r["status"] == "ok"]
    by = {"bio": [r for r in ok if r["domain"] == "bio"][:WANT["bio"]], "arxiv": [r for r in ok if r["domain"] == "arxiv"][:WANT["arxiv"]]}
    rows = []
    for dom in ("bio", "arxiv"):
        for r in by[dom]:
            rows.append({"id": f"read-{len(rows):03d}", "family": "read", "domain": dom, "question": r["question"],
                         "options": r["options"], "target": r["target"], "gold": [r["paper"]], "evidence": r["evidence"],
                         "paper_title": r["title"], "window": list(WINDOW)})
    write_jsonl(f"{OUT}/read.jsonl", rows)
    why = {}
    for r in done.values():
        if r["status"] != "ok":
            why[r["why"].split(" not ")[0][:40]] = why.get(r["why"].split(" not ")[0][:40], 0) + 1
    print(f"wrote {len(rows)} questions ({ {d: len(v) for d, v in by.items()} }); drafted {len(done)}; dropped: {why}")


if __name__ == "__main__":
    main()
