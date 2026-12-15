"""ReAct baseline with the nine Tomesphere tools, for AstaBench paper-finding tasks.

    inspect eval TASK --solver tome_agent.py@tome_agent -S cutoff=YYYY-MM-DD --model PROVIDER/MODEL

Tools come from the local tool server (toolserver.ts), which runs the MCP server's own
dispatchTool code. search_papers always gets date_max = the day before the task's cutoff.
The agent answers with Tomesphere ids (arXiv ID, PMCID or DOI); they are mapped to
Semantic Scholar corpus ids with the S2 batch API before scoring. tools=false runs the
same agent with no tools.
"""
import asyncio
import datetime as dt
import json
import os
import re
from inspect import Parameter, Signature

import httpx
from inspect_ai.agent import AgentPrompt, AgentSubmit, as_solver, react
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.tool import ToolDef, ToolParam, ToolParams
from inspect_ai.util import LimitExceededError, message_limit, store

TOOL_URL = os.environ.get("TOME_TOOLS", "http://127.0.0.1:7900")
OPEN_TOOL_URL = os.environ.get("OPEN_TOOLS", "http://127.0.0.1:7902")  # open_toolserver.py (backend="open")
OPEN_ARXIV_TOOL_URL = os.environ.get("OPEN_ARXIV_TOOLS", "http://127.0.0.1:7903")  # the same, arXiv API (backend="open_arxiv")
PY_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool, "array": list, "object": dict}
BUDGET = 25  # tool calls before the agent is told to submit (the hard stop is max_messages)

# How the prompts describe the tools, per backend: Tomesphere, or the open-API baseline
# (open_toolserver.py: the three core tools over OpenAlex and Europe PMC).
DESC = {
    "tomesphere": "the Tomesphere tools: 8.6M arXiv and biomedical papers (PubMed Central, bioRxiv, medRxiv, eLife, F1000Research) with summaries, full text, citations, similar papers and linked entities",
    "open": "tools built on the free OpenAlex and Europe PMC APIs: search over OpenAlex (all disciplines) and Europe PMC (PubMed, PubMed Central, preprints), abstracts, and open-access full text from PubMed Central",
    "open_arxiv": "tools built on the free arXiv API: search over arXiv, abstracts, and full text from arXiv's HTML versions",
}

PROMPT = """You search the scientific literature with {desc}.
Knowledge cutoff: only papers published before {cutoff} count, and search_papers only returns those.
Paper ids from the tools are arXiv IDs, PMC IDs or DOIs. Use exactly those ids as paper_id in your answer.
Search with several phrasings, read the most promising papers (get_paper, get_full_text) to check them, and follow citations or similar papers when useful. Only call the tools listed, and only use paper ids that a tool returned.
You have about 25 tool calls. Submit a ranked list of up to {n_results} candidate papers, most likely first, even if you are not sure of the top one.
When you are done, call submit() with only the JSON answer the task asks for."""

QA_PROMPT = """You answer multiple-choice questions about the biology literature with {desc}.
Only papers published before {cutoff} count, and search_papers only returns those.
Find the paper the question is about with search_papers, then read it with get_full_text: the answer is usually in the results, methods or figure legends. Only call the tools listed.
You have about 25 tool calls. If the papers you read do not contain the answer, choose the "Insufficient information" option.
When you are done, call submit() with only the JSON answer the question asks for."""

NO_TOOLS_QA_PROMPT = """Answer the multiple-choice question from your own knowledge; you have no tools.
Call submit() with only the JSON answer the question asks for."""

NO_TOOLS_PROMPT = """Answer from your own knowledge; you have no tools. Only papers published before {cutoff} count.
For paper_id give an arXiv ID, a PMC ID or a DOI.
Call submit() with only the JSON answer the task asks for."""


def _tool(spec: dict, date_max: str | None, url: str = TOOL_URL) -> ToolDef:
    name = spec["name"]
    schema = spec.get("inputSchema") or {}

    async def post(**kwargs) -> str:
        dm = store().get("tome_date_max") or date_max  # a per-sample cutoff wins
        if name == "search_papers" and dm:
            given = kwargs.get("date_max")
            kwargs["date_max"] = min(given, dm) if isinstance(given, str) and given else dm
        if name == "search_papers" and (dn := store().get("tome_date_min")):  # a date window (tomebench), not only a cutoff
            given = kwargs.get("date_min")
            kwargs["date_min"] = max(given, dn) if isinstance(given, str) and given else dn
        # Free APIs queue calls (arXiv allows one request every 3 seconds), so allow a long wait.
        async with httpx.AsyncClient(timeout=300) as c:
            r = await c.post(f"{url}/call", json={"name": name, "arguments": kwargs})
        d = r.json()
        text = "\n".join(x.get("text", "") for x in d.get("content", []))
        seen = store().get("tome_seen", [])
        seen += [i for i in re.findall(r"^\s*- \[([^\]]+)\]", text, re.M) if i not in seen]
        store().set("tome_seen", seen)
        # Tool-call budget: remind the agent before it runs out of steps, so the answer is its own.
        n = store().get("tome_calls", 0) + 1
        store().set("tome_calls", n)
        note = ""
        if n >= BUDGET:
            note = f"\n\n[Tool budget used ({n} calls). Call submit() now with your ranked list.]"
        elif n >= BUDGET - 6:
            note = f"\n\n[{n} of {BUDGET} tool calls used. Start ranking your candidates and submit soon.]"
        return text[:30000] + note  # keep one tool result within a sane share of the context

    props = {k: ToolParam(**{f: v for f, v in p.items() if f in ("type", "description", "enum", "items", "default")})
             for k, p in (schema.get("properties") or {}).items()}
    # inspect maps tool-call arguments onto the function signature, so give `call` a typed
    # keyword-only signature matching the schema (optional arguments default to None).
    required = set(schema.get("required", []))
    params = [
        Parameter(k, Parameter.KEYWORD_ONLY, annotation=PY_TYPES.get(p.get("type"), str),
                  default=Parameter.empty if k in required else None)
        for k, p in (schema.get("properties") or {}).items()
    ]

    async def call(**kwargs) -> str:
        return await post(**{k: v for k, v in kwargs.items() if v is not None})

    call.__signature__ = Signature(params, return_annotation=str)
    call.__annotations__ = {p.name: p.annotation for p in params} | {"return": str}
    return ToolDef(call, name=name, description=spec.get("description", ""),
                   parameters=ToolParams(properties=props, required=schema.get("required", [])))


def _s2_id(pid: str) -> str | None:
    pid = pid.strip()
    if m := re.fullmatch(r"(?i)pmid:(\d+)", pid):  # the open-API baseline's PubMed ids
        return f"PMID:{m.group(1)}"
    if m := re.fullmatch(r"(?i:pmc)?(\d+)", pid):  # the tools never return corpus ids; bare digits are PMC numbers
        return f"PMCID:{m.group(1)}"
    if pid.startswith("10."):
        return f"DOI:{pid}"
    if re.fullmatch(r"(arxiv:)?(\d{4}\.\d{4,5}|[a-z-]+(\.[A-Z]{2})?/\d{7})(v\d+)?", pid, re.I):
        return "ARXIV:" + re.sub(r"(?i)^arxiv:|v\d+$", "", pid)
    return None


async def _to_corpus_ids(ids: list[str]) -> dict[str, str]:
    """Map Tomesphere ids to S2 corpus ids (unmapped ids are left out)."""
    out, want = {}, {}
    for pid in ids:
        if s2 := _s2_id(pid):
            want[pid] = s2
    keys = list(want)
    async with httpx.AsyncClient(timeout=60) as c:
        for i in range(0, len(keys), 400):
            chunk = keys[i:i + 400]
            for attempt in range(6):
                r = await c.post("https://api.semanticscholar.org/graph/v1/paper/batch",
                                 params={"fields": "corpusId"}, json={"ids": [want[k] for k in chunk]})
                if r.status_code == 200:
                    for k, hit in zip(chunk, r.json()):
                        if hit and hit.get("corpusId"):
                            out[k] = str(hit["corpusId"])
                    break
                await asyncio.sleep(2 ** attempt)
    return out


def _parse_answer(text: str) -> list[dict]:
    """The submitted results; for an answer that is not valid JSON (Claude Sonnet 5.5 often drops the last closing
    brace), the paper ids it names (tomebench/parse_audit.py)."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return []
    try:
        d = json.loads(m.group(0))
        results = (d.get("output") or d).get("results") or []
    except (json.JSONDecodeError, AttributeError):
        return [{"paper_id": p} for p in dict.fromkeys(re.findall(r'"paper_id"\s*:\s*"([^"]+)"', text))]
    return [r for r in results if isinstance(r, dict) and r.get("paper_id")]


def _url(backend: str) -> str:
    return {"tomesphere": TOOL_URL, "open": OPEN_TOOL_URL, "open_arxiv": OPEN_ARXIV_TOOL_URL}[backend]


def _specs(tools: bool, only: str | list, backend: str = "tomesphere") -> list[dict]:
    """The tool specs; only="search_papers,get_paper" keeps a subset (for ablations)."""
    if not tools:
        return []
    specs = httpx.get(f"{_url(backend)}/tools", timeout=30).json()
    names = only.split(",") if isinstance(only, str) else only  # -S only=a,b arrives as a list
    keep = {str(n).strip() for n in names if str(n).strip()}
    return [s for s in specs if not keep or s["name"] in keep]


def _date_max(cutoff) -> str | None:
    if not cutoff:
        return None
    return (dt.date.fromisoformat(str(cutoff)) - dt.timedelta(days=1)).isoformat()


@solver
def tome_agent(cutoff: str | None = None, tools: bool = True, max_messages: int = 70,
               map_ids: bool = True, n_results: int = 30, only: str = "", backend: str = "tomesphere") -> Solver:
    """cutoff=None: each sample brings its own in metadata["cutoff"] (and states it in its
    input). map_ids=False leaves the ids as the tools return them (for arXiv-ID gold sets).
    backend="open" runs the same agent on the open-API baseline tools (open_toolserver.py)."""
    date_max = _date_max(cutoff)
    specs = _specs(tools, only, backend)
    agent = react(
        prompt=AgentPrompt(
            instructions=(PROMPT if tools else NO_TOOLS_PROMPT).format(
                desc=DESC[backend], cutoff=cutoff or "the date given in the task", n_results=n_results),
            assistant_prompt="Think briefly about what to do next before each tool call.",
        ),
        tools=[_tool(s, date_max, _url(backend)) for s in specs],
        submit=AgentSubmit(name="submit", description="Submit the final JSON answer.", answer_only=True),
        truncation="auto",
    )
    run_agent = as_solver(agent)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        if state.metadata.get("cutoff"):
            store().set("tome_date_max", _date_max(state.metadata["cutoff"]))
        try:
            with message_limit(max_messages):
                state = await run_agent(state, generate)
        except LimitExceededError:
            pass
        results = _parse_answer(state.output.completion)
        # The agent ran out of steps without submitting: answer with the papers its tools
        # returned, in the order they were first seen.
        state.metadata["tome_fallback"] = not results
        if not results:
            results = [{"paper_id": i, "markdown_evidence": ""} for i in store().get("tome_seen", [])[:n_results]]
        if not map_ids:
            state.metadata["tome_raw_ids"] = [str(r["paper_id"]) for r in results]
            state.output.completion = json.dumps({"output": {"results": results}})
            return state
        mapping = await _to_corpus_ids([str(r["paper_id"]) for r in results])
        mapped, seen = [], set()
        for r in results:
            cid = mapping.get(str(r["paper_id"]))
            if cid and cid not in seen:
                seen.add(cid)
                mapped.append({"paper_id": cid, "markdown_evidence": str(r.get("markdown_evidence", ""))})
        state.metadata["tome_raw_ids"] = [str(r["paper_id"]) for r in results]
        state.metadata["tome_unmapped"] = [str(r["paper_id"]) for r in results if str(r["paper_id"]) not in mapping]
        state.output.completion = json.dumps({"output": {"results": mapped}})
        return state

    return solve


@solver
def tome_qa(cutoff: str, tools: bool = True, max_messages: int = 70, only: str = "",
            backend: str = "tomesphere") -> Solver:
    """The same agent and tools for multiple-choice questions (AstaBench): the answer
    is passed to the task's scorer unchanged."""
    cutoff = str(cutoff)
    date_max = _date_max(cutoff)
    specs = _specs(tools, only, backend)
    agent = react(
        prompt=AgentPrompt(
            instructions=(QA_PROMPT if tools else NO_TOOLS_QA_PROMPT).format(desc=DESC[backend], cutoff=cutoff),
            assistant_prompt="Think briefly about what to do next before each tool call.",
        ),
        tools=[_tool(s, date_max, _url(backend)) for s in specs],
        submit=AgentSubmit(name="submit", description="Submit the final JSON answer.", answer_only=True),
        truncation="auto",
    )
    run_agent = as_solver(agent)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        try:
            with message_limit(max_messages):
                state = await run_agent(state, generate)
        except LimitExceededError:
            pass
        # Models submit the letter in different wrappings (E, "E", {"answer": "E"}); pass the
        # scorer the {"answer": "<letter>"} form it documents.
        text = (state.output.completion or "").strip()
        m = re.search(r'"answer"\s*:\s*"?([A-Z])\b', text) or re.fullmatch(r'\W*([A-Z])\W*', text)
        state.metadata["tome_submitted"] = bool(m)
        if m:
            state.output.completion = json.dumps({"answer": m.group(1)})
        return state

    return solve
