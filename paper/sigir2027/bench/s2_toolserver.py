"""Tool server for the Semantic Scholar baseline (written 2026-11-27): the corpus tools AstaBench gives its agents,
over Semantic Scholar's public API with a free personal key (1 request a second), with the same interface and output
format as the other tool servers.

    set -a; . ./.env.s2; set +a
    S2_PORT=7918 .venv/bin/python -u s2_toolserver.py                   # :7918, backend=s2

Tools: search_papers (relevance search over titles and abstracts), snippet_search (passages of full text, of the whole
index or of given papers), get_paper, citations, references. The API serves no full text, so there is no
get_full_text; snippet_search with paper_ids reads passages of one paper. snippet_search without paper_ids keeps
the window in S2_WINDOW (the harness clamps dates for search_papers only).

GET /tools -> tool specs; POST /call {name, arguments} -> {"content": [{"type": "text", "text": ...}]}
Ids are PMC IDs, arXiv IDs, DOIs, PMID:<n> or CorpusId:<n>, in that order of preference. Requests go one at a time,
1.2 s after the previous answer, with exponential backoff on refusals; snippet results carry only corpus ids, so their
other ids come from one batch lookup, cached (seeded from logs/diag/s2_retrieval_cids.json).
"""
import json
import os
import random
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

PORT = int(os.environ.get("S2_PORT", 7918))
KEY = os.environ["S2_API_KEY"]
WINDOW = os.environ.get("S2_WINDOW", "2026-01-01:2026-05-31")
API = "https://api.semanticscholar.org/graph/v1"
CIDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "diag", "s2_retrieval_cids.json")
FIELDS = "title,year,venue,authors,abstract,externalIds,publicationDate"
client = httpx.Client(timeout=120, headers={"x-api-key": KEY})
slot, last = threading.Lock(), [0.0]
ext_cache: dict = json.load(open(CIDS)) if os.path.exists(CIDS) else {}

ID_HELP = "a PMC ID (PMC5339222), PMID:<number>, a DOI (10.…), an arXiv ID (2401.12345) or CorpusId:<number>"
DATES = {"date_min": {"type": "string", "description": "Earliest publication date, YYYY-MM-DD (inclusive)."},
         "date_max": {"type": "string", "description": "Latest publication date, YYYY-MM-DD (inclusive)."}}
TOOLS = [
    {"name": "search_papers",
     "description": "Relevance search over the titles and abstracts of Semantic Scholar (200M+ papers, all fields). It "
                    "favours papers that contain every query word, so use a few keywords. Each hit returns id, title, "
                    "year, venue, authors and the start of the abstract.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "A few keywords, e.g. 'ADAR RNA editing thermotolerance'."},
         "k": {"type": "integer", "description": "Number of results (default 10, max 25).", "default": 10}} | DATES,
         "required": ["query"]}},
    {"name": "snippet_search",
     "description": "Search passages of full text (and titles and abstracts) in Semantic Scholar's open-access papers. "
                    "Each hit returns the paper and a passage of about 500 words. Give paper_ids to search within those "
                    "papers only, e.g. to read a paper's results.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "What the passage should say, in words."},
         "paper_ids": {"type": "string", "description": f"Optional comma-separated paper ids ({ID_HELP})."},
         "k": {"type": "integer", "description": "Number of passages (default 10, max 25).", "default": 10}},
         "required": ["query"]}},
    {"name": "get_paper",
     "description": f"Fetch a paper's metadata, abstract and TLDR. Accepts {ID_HELP}.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "Paper id."}},
                     "required": ["id"]}},
    {"name": "citations",
     "description": f"Papers that cite the given paper, from Semantic Scholar's citation graph. Accepts {ID_HELP}. "
                    f"Optional date_min/date_max (YYYY-MM-DD) keep citing papers published in that range.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "Paper id."}} | DATES,
                     "required": ["id"]}},
    {"name": "references",
     "description": f"The reference list of the given paper, from Semantic Scholar. Accepts {ID_HELP}.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "Paper id."}},
                     "required": ["id"]}},
]


def _send(method: str, path: str, **kw):
    """One request at a time, 1.2 s after the previous answer; retries refusals with exponential backoff.
    Returns the JSON body, or None for a 4xx other than 429 (an unknown id, say)."""
    for n in range(1, 12):
        with slot:
            time.sleep(max(0.0, last[0] + 1.2 - time.time()))
            try:
                r = client.request(method, f"{API}/{path}", **kw)
            except httpx.HTTPError:
                r = None
            finally:
                last[0] = time.time()
        if r is not None and r.status_code == 200:
            return r.json()
        if r is not None and r.status_code < 500 and r.status_code != 429:
            return None
        time.sleep(min(60.0, 2.0 ** (n - 1)) * (0.5 + random.random() / 2))
    raise RuntimeError("Semantic Scholar did not answer (rate limit); try again")


def _s2(pid: str) -> str | None:
    """A tool id -> Semantic Scholar's id syntax."""
    pid = pid.strip().strip("[]")
    if m := re.fullmatch(r"(?i)corpus(?:id)?:?\s*(\d+)", pid):
        return f"CorpusId:{m.group(1)}"
    if m := re.fullmatch(r"(?i)pmid:\s*(\d+)", pid):
        return f"PMID:{m.group(1)}"
    if m := re.fullmatch(r"(?i)pmc(\d+)", pid):
        return f"PMCID:{m.group(1)}"
    if pid.startswith("10."):
        return f"DOI:{pid}"
    if m := re.fullmatch(r"(?i)(?:arxiv:)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", pid):
        return f"ARXIV:{m.group(1)}"
    if re.fullmatch(r"[0-9a-f]{40}", pid):
        return pid
    return None


def _id(ext: dict, cid) -> str:
    if ext.get("PubMedCentral"):
        return f"PMC{ext['PubMedCentral']}"
    if ext.get("ArXiv"):
        return ext["ArXiv"]
    if ext.get("DOI"):
        return ext["DOI"].lower()
    if ext.get("PubMed"):
        return f"PMID:{ext['PubMed']}"
    return f"CorpusId:{cid or ext.get('CorpusId')}"


def _line(p: dict, text: str = "", width: int = 280) -> str:
    meta = " · ".join(str(x) for x in (p.get("year"), p.get("venue")) if x)
    names = [a if isinstance(a, str) else a.get("name") for a in (p.get("authors") or [])[:3]]  # snippets give strings
    names = [x for x in names if x]
    by = f" — {', '.join(names)}" if names else ""
    text = " ".join((text or p.get("abstract") or "").split())
    more = text[:width] + ("…" if len(text) > width else "")
    return f"- [{_id(p.get('externalIds') or {}, p.get('corpusId'))}] {p.get('title') or ''}" + (f" ({meta})" if meta else "") + by + \
        (f"\n   {more}" if more else "")


def _window(date_min, date_max) -> str | None:
    if not (date_min or date_max):
        return None
    return f"{date_min or ''}:{date_max or ''}"


def search_papers(query: str, k: int = 10, date_min: str | None = None, date_max: str | None = None, **_) -> str:
    k = max(1, min(int(k or 10), 25))
    if date_min and date_max and str(date_min) > str(date_max):
        return f'No papers found for query: "{query}" (in the dates given).'
    words = " ".join(re.findall(r"[\w.]+", query))  # hyphenated terms match nothing
    params = {"query": words, "limit": k, "fields": FIELDS}
    if w := _window(date_min, date_max):
        params["publicationDateOrYear"] = w
    hits = (_send("GET", "paper/search", params=params) or {}).get("data") or []
    if not hits:
        return f'No papers found for query: "{query}".'
    return f'Top {len(hits)} papers for "{query}":\n\n' + "\n".join(_line(p) for p in hits)


def _externals(cids: list[str]) -> None:
    todo = [c for c in dict.fromkeys(cids) if c and c not in ext_cache]
    for n in range(0, len(todo), 500):
        chunk = todo[n:n + 500]
        got = _send("POST", "paper/batch", params={"fields": "externalIds"}, json={"ids": [f"CorpusId:{c}" for c in chunk]})
        for c, hit in zip(chunk, got or []):
            ext_cache[c] = (hit or {}).get("externalIds") or {}


def snippet_search(query: str, paper_ids: str | None = None, k: int = 10, **_) -> str:
    k = max(1, min(int(k or 10), 25))
    params = {"query": " ".join(re.findall(r"[\w.]+", query)), "limit": k}
    if paper_ids:
        ids = [s for s in (_s2(x) for x in str(paper_ids).split(",")) if s]
        if not ids:
            return f"Unknown paper ids: {paper_ids}. Use {ID_HELP}."
        params["paperIds"] = ",".join(ids)
    else:
        params["publicationDateOrYear"] = WINDOW
    data = (_send("GET", "snippet/search", params=params) or {}).get("data") or []
    if not data:
        return f'No passages found for "{query}".'
    _externals([str((d.get("paper") or {}).get("corpusId") or "") for d in data])
    lines = []
    for d in data:
        p = dict(d.get("paper") or {})
        p["externalIds"] = ext_cache.get(str(p.get("corpusId")), {})
        lines.append(_line(p, (d.get("snippet") or {}).get("text") or "", 1500 if paper_ids else 500))
    return f'Top {len(lines)} passages for "{query}":\n\n' + "\n".join(lines)


def get_paper(id: str, **_) -> str:
    s = _s2(id)
    p = _send("GET", f"paper/{s}", params={"fields": FIELDS + ",tldr"}) if s else None
    if not p:
        return f"No paper found for id {id}."
    ext = p.get("externalIds") or {}
    names = ", ".join(a.get("name", "") for a in (p.get("authors") or [])[:10])
    meta = " · ".join(str(x) for x in (names, p.get("venue"), p.get("publicationDate") or p.get("year"),
                                        ext.get("DOI") and f"DOI {ext['DOI']}",
                                        ext.get("PubMedCentral") and f"PMC{ext['PubMedCentral']}",
                                        ext.get("ArXiv") and f"arXiv {ext['ArXiv']}") if x)
    tldr = ((p.get("tldr") or {}).get("text") or "")
    return f"# {p.get('title')}\n\n{meta}\n\n## Abstract\n\n{p.get('abstract') or '(no abstract available)'}" + \
        (f"\n\n## TLDR\n\n{tldr}" if tldr else "")


def _graph(id: str, kind: str, date_min: str | None, date_max: str | None) -> str:
    s = _s2(id)
    if not s:
        return f"Unknown paper id {id}. Use {ID_HELP}."
    key = "citingPaper" if kind == "citations" else "citedPaper"
    rows, offset = [], 0
    params = {"fields": "title,year,venue,externalIds,publicationDate", "limit": 1000}
    if w := _window(date_min, date_max):
        params["publicationDateOrYear"] = w  # filtered by the API, before its 10,000-row paging limit
    while offset < 9000:  # the API pages by 1,000 up to 10,000
        d = _send("GET", f"paper/{s}/{kind}", params=params | {"offset": offset})
        if d is None:
            return f"No Semantic Scholar record for {id}." if not rows else ""
        rows += [x.get(key) or {} for x in d.get("data") or []]
        if d.get("next") is None:
            break
        offset = d["next"]
    keep = [p for p in rows if p.get("title")]
    if not keep:
        return f"No {kind} found for {id} in Semantic Scholar" + (" (in the dates given)." if date_min or date_max else ".")
    lines = [f"- [{_id(p.get('externalIds') or {}, None)}] {p.get('title')} ({p.get('year') or ''} · {p.get('venue') or ''})"
             for p in keep[:200]]
    word = "cite" if kind == "citations" else "are cited by"
    return f"{len(keep)} papers {word} {id} (Semantic Scholar){', showing 200' if len(keep) > 200 else ''}:\n" + "\n".join(lines)


def citations(id: str, date_min: str | None = None, date_max: str | None = None, **_) -> str:
    return _graph(id, "citations", date_min, date_max)


def references(id: str, **_) -> str:
    return _graph(id, "references", None, None)


DISPATCH = {"search_papers": search_papers, "snippet_search": snippet_search, "get_paper": get_paper,
            "citations": citations, "references": references}


class Handler(BaseHTTPRequestHandler):
    def _send(self, body, code: int = 200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(TOOLS) if self.path == "/tools" else self._send({"error": "not found"}, 404)

    def do_POST(self):
        if self.path != "/call":
            return self._send({"error": "not found"}, 404)
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)) or b"{}")
        fn = DISPATCH.get(str(body.get("name")))
        try:
            if not fn:
                raise ValueError(f"unknown tool {body.get('name')}")
            text = fn(**(body.get("arguments") or {}))
            self._send({"content": [{"type": "text", "text": text}]})
        except Exception as e:  # same shape as toolserver.ts errors
            self._send({"content": [{"type": "text", "text": f"Error: {e}"}], "isError": True})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"s2 toolserver on :{PORT} ({len(ext_cache)} cached ids)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
