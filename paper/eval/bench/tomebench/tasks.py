"""Inspect tasks for the benchmark: find-all questions (registry, cite) and reading questions (read).

    ./run_eval.sh <model> tomebench/tasks.py@registry tomebench/agent.py@find_all logs/tb/<lane> -S backend=offline
    ./run_eval.sh <model> tomebench/tasks.py@cite     tomebench/agent.py@find_all logs/tb/<lane> -S backend=offline
    ./run_eval.sh <model> tomebench/tasks.py@read     tomebench/agent.py@read_qa  logs/tb/<lane> -S backend=offline

Find-all answers are scored as sets after mapping each id the agent gives (release id, DOI, PMCID, PMID, arXiv id,
OpenAlex id) to the release id: recall, precision and F1 against the answer set. Reading answers are scored by
letter: accuracy, and precision over the questions the agent did not answer with "Insufficient information".
"""
import json
import os
import re

from inspect_ai import Task, task
from inspect_ai.dataset import MemoryDataset, Sample
from inspect_ai.scorer import Score, Target, mean, scorer, stderr
from inspect_ai.solver import TaskState

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "data", "tomebench")
FIND_INPUT = """{question}

Answer with JSON: {{"output": {{"results": [{{"paper_id": "<id>", "markdown_evidence": "<title and why it meets the condition>"}}, ...]}}}}, listing every paper you found that meets the condition."""
READ_INPUT = """{question}

{options}

Answer with JSON: {{"answer": "<letter>"}}."""
_ids = None


def ids() -> dict:
    """Any identifier of a window paper -> its release id (built by tomebench/window_ids.py)."""
    global _ids
    if _ids is None:
        _ids = {}
        for line in open(f"{DATA}/window_ids.tsv"):
            k, v = line.rstrip("\n").split("\t")
            _ids[k] = v
    return _ids


def norm_id(raw: str) -> str:
    s = str(raw).strip().strip("[]()<>.,;").strip()
    s = re.sub(r"(?i)^(https?://)?(www\.)?(arxiv\.org/(abs|pdf|html)/|(dx\.)?doi\.org/|openalex\.org/|ncbi\.nlm\.nih\.gov/pmc/articles/)", "", s)
    s = re.sub(r"(?i)^(arxiv|doi|pmcid):\s*", "", s).rstrip("/")
    if m := re.fullmatch(r"(?i)pmid:?\s*(\d+)", s):
        return "pmid:" + m.group(1)
    if re.fullmatch(r"(?i)pmc\d+", s):
        return s.upper()
    if re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", s):
        return re.sub(r"v\d+$", "", s)
    if m := re.fullmatch(r"(?i)10\.48550/arxiv\.(\d{4}\.\d{4,5})(v\d+)?", s):  # arXiv's own DOI
        return m.group(1)
    if s.lower().startswith("10."):
        return s.lower()
    return s


def to_release(raw: str) -> str:
    k = norm_id(raw)
    return ids().get(k) or ids().get(k.lower()) or k


def _answers(state: TaskState) -> list[str]:
    try:
        res = json.loads(state.output.completion)["output"]["results"]
    except (json.JSONDecodeError, KeyError, TypeError):
        return []
    return list(dict.fromkeys(to_release(r["paper_id"]) for r in res if isinstance(r, dict) and r.get("paper_id")))


@scorer(metrics={"recall": [mean(), stderr()], "precision": [mean()], "f1": [mean(), stderr()], "all_found": [mean()]})
def set_match():
    async def score(state: TaskState, target: Target) -> Score:
        gold = set(json.loads(target.text))
        got = _answers(state)
        hit = len(gold & set(got))
        r = hit / len(gold)
        p = hit / len(got) if got else 0.0
        f = 2 * p * r / (p + r) if p + r else 0.0
        return Score(value={"recall": r, "precision": p, "f1": f, "all_found": float(hit == len(gold))},
                     answer=",".join(got[:100]), explanation=f"{hit} of {len(gold)} found; {len(got)} submitted")

    return score


@scorer(metrics={"accuracy": [mean(), stderr()], "answered": [mean()]})
def letter_match():
    async def score(state: TaskState, target: Target) -> Score:
        try:
            a = json.loads(state.output.completion or "{}").get("answer", "")
        except json.JSONDecodeError:
            a = ""
        insuff = state.metadata["insuff_letter"]
        return Score(value={"accuracy": float(a == target.text), "answered": float(bool(a) and a != insuff)},
                     answer=a, explanation=f"target {target.text}")

    return score


def _rows(name: str, family: str | None, domain: str | None, limit: int | None) -> list[dict]:
    rows = [json.loads(line) for line in open(f"{DATA}/{name}.jsonl")]
    rows = [r for r in rows if (not family or r.get("kind") == family) and (not domain or r.get("domain") == domain)]
    return rows[:limit] if limit else rows


def _find(name: str, kind: str | None, domain: str | None, limit: int | None) -> Task:
    samples = [Sample(id=r["id"], input=FIND_INPUT.format(question=r["question"]), target=json.dumps(r["gold"]),
                      metadata={"n_gold": r["n_gold"], "family": r["family"], "domain": r.get("domain") or r.get("kind")})
               for r in _rows(name, kind, domain, limit)]
    return Task(dataset=MemoryDataset(samples), scorer=set_match())


@task
def registry(kind: str = "", limit: int = 0) -> Task:
    """kind = clinicaltrials or pdb (default both)."""
    return _find("registry", kind or None, None, int(limit) or None)


@task
def cite(domain: str = "", limit: int = 0) -> Task:
    """domain = arxiv or bio (default both)."""
    return _find("cite", None, domain or None, int(limit) or None)


@task
def read(domain: str = "", limit: int = 0) -> Task:
    """domain = arxiv or bio (default both)."""
    samples = []
    for r in _rows("read", None, domain or None, int(limit) or None):
        letters = "ABCDEF"[:len(r["options"])]
        opts = "\n".join(f"{x}. {o}" for x, o in zip(letters, r["options"]))
        samples.append(Sample(id=r["id"], input=READ_INPUT.format(question=r["question"], options=opts), target=r["target"],
                              metadata={"family": "read", "domain": r["domain"], "gold_paper": r["gold"][0],
                                        "insuff_letter": letters[-1]}))
    return Task(dataset=MemoryDataset(samples), scorer=letter_match())
