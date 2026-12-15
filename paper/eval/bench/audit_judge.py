"""Checks each sampled paper's language-model output (summary, contribution, findings, paper type and
linked entities, all made by Qwen3-32B from the title and abstract) against the title and abstract,
with a judge model from another family on Workers AI. Resumable: papers already in OUT are skipped.

    .venv/bin/python audit_judge.py logs/audit/sample200.jsonl logs/audit/judge_glm-5.3.jsonl @cf/zai-org/glm-5.3
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

URL = "http://127.0.0.1:7901/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1/chat/completions"
TYPES = ["genes", "proteins", "chemicals", "diseases", "species"]
PAPER_TYPES = "empirical | theoretical | survey | method | benchmark | position"

SYSTEM = f"""You audit machine-generated annotations of a scientific paper. The annotations were produced
from the paper's title and abstract only, so judge them against the title and abstract only.

Items:
- S items are statements (a plain-language summary for non-experts, the paper's contribution, and its findings).
  supported: everything it says is stated in, or directly follows from, the title and abstract. Plain-language
    rewording and simplification are fine.
  unsupported: it adds a fact, number, method, population, mechanism or conclusion that the title and abstract
    do not state, or overstates a claim (e.g. "proves" for "suggests", causal for correlational).
  contradicted: it conflicts with the title or abstract.
- T is the paper type, one of: {PAPER_TYPES}. correct if it is a reasonable choice for this paper, else wrong.
- E items are named entities, each a mention linked to a database concept (name and identifier shown).
  in_text: true if the mention (or a trivial variant: case, plural, hyphen) appears in the title or abstract.
  verdict: correct if the mention is an entity of the listed type and the linked concept is the one the paper
    means (right gene AND right organism where that matters, right chemical, right disease, right species);
    wrong_concept if it is linked to a different concept (e.g. a bacterial gene linked to a human gene with the
    same symbol, an abbreviation resolved to an unrelated name); wrong_type if the mention is not an entity of
    that type (e.g. a cell line, method, or generic word listed as a gene or chemical).

Return ONLY JSON, no markdown:
{{"statements": [{{"item": "S1", "verdict": "supported|unsupported|contradicted", "reason": "short"}}],
 "paper_type": {{"verdict": "correct|wrong", "reason": "short"}},
 "entities": [{{"item": "E1", "in_text": true, "verdict": "correct|wrong_concept|wrong_type", "reason": "short"}}]}}
Give one entry for every S and E item, in order. Keep each reason under 25 words."""


def entity_items(ents: dict) -> list[tuple[str, dict]]:
    return [(t, e) for t in TYPES for e in (ents.get(t) or [])]


def render(p: dict) -> str:
    lines = [f"Title: {p['title']}", "", f"Abstract: {p['abstract']}", "", "Annotations:"]
    stmts = [("summary", p["tldr"]), ("contribution", p["contribution"])] + [("finding", f) for f in p["findings"]]
    for i, (kind, text) in enumerate(s for s in stmts if s[1]):
        lines.append(f"S{i + 1} ({kind}): {text}")
    lines.append(f"T (paper type): {p['paper_type']}")
    for i, (t, e) in enumerate(entity_items(p["entities"])):
        ids = ", ".join(f"{k}={v}" for k, v in e.items() if k not in ("name", "mention", "label", "organism", "symbol"))
        org = f", organism {e['organism']}" if e.get("organism") else ""
        lines.append(f'E{i + 1} ({t}): mention "{e.get("mention")}" -> {e.get("label")} ({ids}{org})')
    return "\n".join(lines)


def call(model: str, prompt: str, system: str | None = SYSTEM) -> dict:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = json.dumps({"model": model, "temperature": 0, "max_tokens": int(os.environ.get("AUDIT_MAX_TOKENS", 12000)), "messages": msgs}).encode()
    for attempt in range(6):
        try:
            req = urllib.request.Request(URL, body, {"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=600) as r:
                d = json.load(r)
            text = d["choices"][0]["message"]["content"] or ""
            text = re.sub(r"^```(json)?|```$", "", text.strip()).strip()
            return {"verdict": json.loads(text), "usage": d.get("usage")}
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError) as e:
            err = repr(e)[:300]
            time.sleep(10 * (attempt + 1))
    return {"error": err}


def main(src: str, out: str, model: str):
    papers = [json.loads(l) for l in open(src)]
    done = set()
    try:
        done = {json.loads(l)["id"] for l in open(out) if "error" not in json.loads(l)}
    except FileNotFoundError:
        pass
    todo = [p for p in papers if p["id"] not in done]
    print(f"{len(papers)} papers, {len(done)} done, {len(todo)} to judge with {model}", flush=True)
    lock = Lock()

    def one(p):
        prompt = render(p)
        res = call(model, prompt)
        with lock, open(out, "a") as f:
            f.write(json.dumps({"id": p["id"], "n": p["n"], "model": model, "prompt": prompt, **res}) + "\n")
            print(p["n"], p["id"], "error" if "error" in res else "ok", flush=True)

    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, todo))


if __name__ == "__main__":
    main(*sys.argv[1:4])
