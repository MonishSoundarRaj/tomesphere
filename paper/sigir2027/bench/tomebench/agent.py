"""Benchmark agents: the ReAct agent of tome_agent.py with prompts for find-all questions (find_all) and
multiple-choice reading questions (read_qa), on one of several tool back ends.

    backend=offline           tomebench/offline_toolserver.py :7910 (the 8 tools of the released offline server)
    backend=offline_records   the same + find_papers_citing_record (:7911, TOME_EXTRA=records)
    backend=offline_ft        the same 8 tools, search_papers also over full text (:7912, TOME_EXTRA=fulltext; window index)
    backend=offline_fta       the same over the whole snapshot's full-text index (:7913, FT_INDEX=release/offline_index/bm25_fulltext)
    backend=offline_fta_rec   offline_fta + find_papers_citing_record on the corrected links (:7914, TOME_EXTRA=fulltext,records,links_v2)
    backend=hosted            toolserver.ts :7904 (the live Tomesphere MCP tools)
    backend=open              open_toolserver.py :7902 (Europe PMC + OpenAlex APIs)
    backend=open_cit          the same + citations/references from Europe PMC (:7906, OPEN_GRAPH=1)
    backend=open_v2           open_cit set up as a careful user would (:7926, OPEN_V2=1 OPEN_GRAPH=1, an OpenAlex key):
                              Europe PMC query fields, OpenAlex citations too, arXiv HTML full text (2026-12-01)
    backend=s2                s2_toolserver.py :7918 (Semantic Scholar API with a free key: AstaBench's corpus tools)
    tools=false               no tools

Every sample carries its date window in metadata; search_papers always gets it as date_min/date_max.
"""
import json
import os
import re
import sys

from inspect_ai.agent import AgentPrompt, AgentSubmit, as_solver, react
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.util import LimitExceededError, message_limit, store

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tome_agent import _parse_answer, _tool  # noqa: E402

import httpx  # noqa: E402

URLS = {"offline": os.environ.get("OFFLINE_TOOLS", "http://127.0.0.1:7910"),
        "offline_records": os.environ.get("OFFLINE_RECORD_TOOLS", "http://127.0.0.1:7911"),
        "offline_ft": os.environ.get("OFFLINE_FT_TOOLS", "http://127.0.0.1:7912"),
        "offline_fta": os.environ.get("OFFLINE_FTA_TOOLS", "http://127.0.0.1:7913"),
        "offline_fta_rec": os.environ.get("OFFLINE_FTA_REC_TOOLS", "http://127.0.0.1:7914"),
        "hosted": os.environ.get("TOME_TOOLS", "http://127.0.0.1:7904"),
        "open": os.environ.get("OPEN_TOOLS", "http://127.0.0.1:7902"),
        "open_cit": os.environ.get("OPEN_CIT_TOOLS", "http://127.0.0.1:7906"),
        "open_v2": os.environ.get("OPEN_V2_TOOLS", "http://127.0.0.1:7926"),
        "s2": os.environ.get("S2_TOOLS", "http://127.0.0.1:7918")}
SNAPSHOT = ("the Tomesphere tools over a fixed snapshot of 8.6M arXiv and biomedical papers (PubMed Central, bioRxiv, "
            "medRxiv, eLife, F1000Research): keyword search, metadata, full text, citations, references, similar papers and "
            "linked entities (genes, chemicals, diseases, and the clinical trials, PDB entries and datasets each paper cites)")
DESC = {"offline": SNAPSHOT, "offline_records": SNAPSHOT, "offline_ft": SNAPSHOT.replace("keyword search", "keyword search over full text"),
        "offline_fta": SNAPSHOT.replace("keyword search", "keyword search over full text"),
        "offline_fta_rec": SNAPSHOT.replace("keyword search", "keyword search over full text"),
        "hosted": SNAPSHOT,
        "open": "tools built on the free OpenAlex and Europe PMC APIs: search over OpenAlex (all disciplines) and Europe PMC "
                "(PubMed, PubMed Central, preprints), abstracts, and open-access full text from PubMed Central"}
DESC["open_cit"] = DESC["open"].replace(", abstracts,", ", abstracts, citations and references from Europe PMC,")
DESC["open_v2"] = ("tools built on free APIs: search over Europe PMC (PubMed, PubMed Central, preprints) and arXiv, abstracts, "
                   "citations and references from Europe PMC and OpenAlex (all disciplines), and open-access full text from "
                   "PubMed Central and arXiv")
DESC["s2"] = ("tools built on the Semantic Scholar API (200M+ papers, all fields): keyword search over titles and abstracts, "
              "snippet search over the full text of open-access papers, paper metadata, citations and references")

FIND_PROMPT = """You search the scientific literature with {desc}.
Only papers dated between {start} and {end} count, and search_papers only returns papers in that range.
Paper ids from the tools are arXiv IDs, PMC IDs or DOIs. Use exactly those ids as paper_id in your answer, and only ids that a tool returned.
The task asks for ALL papers that meet a condition. Find candidates (search with several phrasings, follow citations, references and linked records), check each candidate, and submit every paper you found that meets the condition. Do not pad the list with papers you could not check.
You have about 25 tool calls. When you are done, call submit() with only the JSON answer the task asks for."""

READ_PROMPT = """You answer multiple-choice questions about recent research papers with {desc}.
The question is about one paper dated between {start} and {end}; search_papers only returns papers in that range.
Find the paper with search_papers, then read it with get_full_text: the answer is usually in the results, tables or figure legends, not in the abstract. Only call the tools listed.
You have about 25 tool calls. If the papers you read do not contain the answer, choose the "Insufficient information" option.
When you are done, call submit() with only the JSON answer the question asks for."""

# The Semantic Scholar API serves no full text: a paper is read through snippet_search restricted to it.
READ_PROMPT_S2 = READ_PROMPT.replace("then read it with get_full_text:",
                                     "then read it with snippet_search, giving the paper's id as paper_ids:")

NO_TOOLS_FIND = """Answer from your own knowledge; you have no tools. Only papers dated between {start} and {end} count.
For paper_id give an arXiv ID, a PMC ID or a DOI. Call submit() with only the JSON answer the task asks for."""

NO_TOOLS_READ = """Answer the multiple-choice question from your own knowledge; you have no tools.
Call submit() with only the JSON answer the question asks for."""


def _specs(backend: str, tools: bool, only: str | list) -> list[dict]:
    if not tools:
        return []
    specs = httpx.get(f"{URLS[backend]}/tools", timeout=30).json()
    names = only.split(",") if isinstance(only, str) else only
    keep = {str(n).strip() for n in names if str(n).strip()}
    return [s for s in specs if not keep or s["name"] in keep]


def _agent(prompt: str, backend: str, tools: bool, only: str, start: str, end: str):
    specs = _specs(backend, tools, only)
    desc = DESC.get(backend, SNAPSHOT)
    return as_solver(react(
        prompt=AgentPrompt(instructions=prompt.format(desc=desc, start=start, end=end),
                           assistant_prompt="Think briefly about what to do next before each tool call."),
        tools=[_tool(s, None, URLS[backend]) for s in specs],
        submit=AgentSubmit(name="submit", description="Submit the final JSON answer.", answer_only=True),
        truncation="auto"))


@solver
def find_all(backend: str = "offline", tools: bool = True, only: str = "", max_messages: int = 70,
             start: str = "2026-01-01", end: str = "2026-05-31") -> Solver:
    run_agent = _agent(FIND_PROMPT if tools else NO_TOOLS_FIND, backend, tools, only, start, end)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        store().set("tome_date_min", start)
        store().set("tome_date_max", end)
        try:
            with message_limit(max_messages):
                state = await run_agent(state, generate)
        except LimitExceededError:
            pass
        results = _parse_answer(state.output.completion)
        state.metadata["tome_fallback"] = not results  # ran out of steps: no answer (not the papers it saw)
        state.metadata["tome_calls"] = store().get("tome_calls", 0)
        state.output.completion = json.dumps({"output": {"results": results[:100]}})
        return state

    return solve


@solver
def read_qa(backend: str = "offline", tools: bool = True, only: str = "", max_messages: int = 70,
            start: str = "2026-01-01", end: str = "2026-05-31") -> Solver:
    run_agent = _agent((READ_PROMPT_S2 if backend == "s2" else READ_PROMPT) if tools else NO_TOOLS_READ, backend, tools,
                       only, start, end)

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        store().set("tome_date_min", start)
        store().set("tome_date_max", end)
        try:
            with message_limit(max_messages):
                state = await run_agent(state, generate)
        except LimitExceededError:
            pass
        text = (state.output.completion or "").strip()
        m = re.search(r'"answer"\s*:\s*"?([A-F])\b', text) or re.fullmatch(r'\W*([A-F])\W*', text)
        state.metadata["tome_submitted"] = bool(m)
        state.metadata["tome_calls"] = store().get("tome_calls", 0)
        state.metadata["tome_seen"] = store().get("tome_seen", [])[:200]
        state.output.completion = json.dumps({"answer": m.group(1)}) if m else ""
        return state

    return solve
