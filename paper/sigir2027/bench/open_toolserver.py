"""Tool server for the open-API baseline: the three core tools (search_papers, get_paper,
get_full_text) with the same interface and output format as the Tomesphere tool server
(toolserver.ts), backed by free APIs that need no key.

    .venv/bin/python open_toolserver.py                                      # :7902, Europe PMC + OpenAlex
    OPEN_SOURCES=arxiv OPEN_PORT=7903 .venv/bin/python open_toolserver.py    # :7903, arXiv
    ./run_eval.sh <model> <task> tome_agent.py@tome_agent <log dir> -S backend=open ...        # :7902
    ./run_eval.sh <model> <task> tome_agent.py@tome_agent <log dir> -S backend=open_arxiv ...  # :7903

OPEN_GRAPH=1 adds citations and references from Europe PMC's citation endpoints (free, no key), for the cite
questions (added 2026-11-23; the first runs had no citation tool):

    OPEN_GRAPH=1 OPEN_PORT=7906 .venv/bin/python -u open_toolserver.py      # :7906, backend=open_cit

OPEN_V2=1 (2026-12-01) sets the baseline up as a careful user would (see V2 below; OPENALEX_API_KEY in .env.openalex):

    set -a && . ./.env.openalex && set +a && OPEN_V2=1 OPEN_GRAPH=1 OPEN_PORT=7926 .venv/bin/python -u open_toolserver.py

GET /tools -> tool specs; POST /call {name, arguments} -> {"content": [{"type": "text", "text": ...}]}
search_papers interleaves the hits of the configured sources. Ids are PMC IDs, arXiv IDs, DOIs,
PMID:<n> or OpenAlex W ids, in that order of preference.
OpenAlex's free tier allows about 100 searches a day (1,000 credits, 10 per search); once it is
spent, OpenAlex answers 429 for hours and the searches fall back to the other sources.
arXiv asks API clients for at most one request every 3 seconds, which all threads share here.
"""
import html
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

PORT = int(os.environ.get("OPEN_PORT", 7902))
SOURCES = [x.strip() for x in os.environ.get("OPEN_SOURCES", "epmc,openalex").split(",") if x.strip()]
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"
OPENALEX = "https://api.openalex.org"
ARXIV = "https://export.arxiv.org/api/query"
ARXIV_ID = re.compile(r"(?:arxiv:)?(\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", re.I)
OA_FIELDS = "id,doi,ids,display_name,publication_year,primary_location,locations,authorships,abstract_inverted_index"
client = httpx.Client(timeout=40, headers={"User-Agent": "tomesphere-bench (open-API baseline)"})
pool = ThreadPoolExecutor(8)
# OPEN_V2=1 (2026-12-01): the baseline as a careful user would set it up, after reviewers found the first wrapper weaker
# than these free APIs allow. It adds, leaving the default unchanged: Europe PMC's query fields in the search
# description (and such queries go to Europe PMC only); an OpenAlex key (OPENALEX_API_KEY, free, ten times the keyless
# budget); citations and references from OpenAlex as well as Europe PMC, so arXiv papers have them too; arXiv's HTML
# full text for arXiv IDs; a cache of fetched full texts, so reading on does not fetch the article again; and a
# different answer when Europe PMC does not respond than when it has no full text.
V2 = bool(os.environ.get("OPEN_V2"))
OA_KEY = os.environ.get("OPENALEX_API_KEY", "")
FIELDS = re.compile(r"\b(?:TITLE_ABS|TITLE|ABSTRACT|BODY|METHODS|ACCESSION_ID|ACCESSION_TYPE|CITES|AUTH|FIRST_PDATE|SRC):")

ID_HELP = "a PMC ID (PMC5339222), PMID:<number>, a DOI (10.…), an arXiv ID (2401.12345) or an OpenAlex Work ID (W…)"
SOURCE_NAMES = {"openalex": "OpenAlex (all disciplines)", "epmc": "Europe PMC (PubMed, PubMed Central, preprints)",
                "arxiv": "arXiv (physics, mathematics, computer science and related fields)"}
FULL_TEXT_FROM = ("from Europe PMC. Works for papers in PubMed Central" if SOURCES != ["arxiv"]
                  else "from arXiv's HTML versions. Works for most arXiv papers")
TOOLS = [
    {"name": "search_papers",
     "description": "Search the scholarly literature through the free "
                    + " and ".join(SOURCE_NAMES[x] for x in SOURCE_NAMES if x in SOURCES)
                    + " API" + ("s" if len(SOURCES) > 1 else "") + ". Each hit returns id, title, year, venue, authors "
                    "and the start of the abstract.",
     "inputSchema": {"type": "object", "properties": {
         "query": {"type": "string", "description": "Search query, e.g. 'ADAR RNA editing thermotolerance C. elegans'."},
         "k": {"type": "integer", "description": "Number of results (default 10, max 25).", "default": 10},
         "date_min": {"type": "string", "description": "Earliest publication date, YYYY-MM-DD (inclusive)."},
         "date_max": {"type": "string", "description": "Latest publication date, YYYY-MM-DD (inclusive). Use for a knowledge cutoff."}},
         "required": ["query"]}},
    {"name": "get_paper",
     "description": f"Fetch a paper's metadata and abstract. Accepts {ID_HELP}.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "Paper id from search_papers."}},
                     "required": ["id"]}},
    {"name": "get_full_text",
     "description": f"Fetch a paper's open-access full text (methods, results, figure legends, tables) {FULL_TEXT_FROM}. "
                    f"Accepts {ID_HELP}.",
     # max_chars and offset as in the Tomesphere tools (2026-11-29): the harness caps a tool result at 16 KiB, so a
     # long paper is read in pages
     "inputSchema": {"type": "object", "properties": {
         "id": {"type": "string", "description": "Paper id from search_papers."},
         "max_chars": {"type": "integer", "description": "Cut the text after this many characters (default 24000)."},
         "offset": {"type": "integer", "description": "Start this many characters in, to read past an earlier cut (default 0)."}},
         "required": ["id"]}},
]
if V2:
    TOOLS[0]["description"] += (
        " Europe PMC's query syntax works: fields such as TITLE_ABS:, BODY:, METHODS:, ACCESSION_ID: and "
        "ACCESSION_TYPE: (accession numbers Europe PMC finds in a paper's text, e.g. ACCESSION_ID:NCT01234567, or "
        "ACCESSION_ID:6vxx AND ACCESSION_TYPE:pdb) and CITES:<PMID>_MED (papers that cite a given paper), joined with "
        "AND, OR and quotes; such queries go to Europe PMC only.")
    TOOLS[2]["description"] = ("Fetch a paper's open-access full text (methods, results, figure legends, tables): from "
                               "Europe PMC for papers in PubMed Central, from arXiv's HTML versions for arXiv IDs. "
                               f"Accepts {ID_HELP}.")


def _get(url: str, params: dict | None = None, kind: str = "json"):
    """GET with retries on rate limits and server errors; None on 4xx."""
    if OA_KEY and url.startswith(OPENALEX):
        params = (params or {}) | {"api_key": OA_KEY}
    for attempt in range(4):
        try:
            r = client.get(url, params=params)
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            return r.json() if kind == "json" else r.text
        if r.status_code == 429 and float(r.headers.get("retry-after") or 0) > 30:
            return None  # a spent daily budget (OpenAlex): waiting would stall every search
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        return None
    return None


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split()) if el is not None else ""


# ---- OpenAlex -------------------------------------------------------------------------------

def _oa_abstract(inv: dict | None) -> str:
    if not inv:
        return ""
    words = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in words)


def _oa_arxiv(w: dict) -> str | None:
    doi = (w.get("doi") or "").lower()
    if m := re.search(r"10\.48550/arxiv\.(.+)$", doi):
        return m.group(1)
    for loc in w.get("locations") or []:
        if m := re.search(r"arxiv\.org/(?:abs|pdf)/([^?#]+?)(?:v\d+)?(?:\.pdf)?$", loc.get("landing_page_url") or ""):
            return m.group(1)
    return None


def _oa_hit(w: dict) -> dict:
    ids = w.get("ids") or {}
    pmcid = re.search(r"PMC\d+", ids.get("pmcid") or "")
    pmid = re.search(r"(\d+)$", ids.get("pmid") or "")
    doi = (w.get("doi") or "").replace("https://doi.org/", "")
    arxiv = _oa_arxiv(w)
    pid = (pmcid.group(0) if pmcid else arxiv or doi or (f"PMID:{pmid.group(1)}" if pmid else "")
           or w["id"].rsplit("/", 1)[-1])
    src = (w.get("primary_location") or {}).get("source") or {}
    return {"id": pid, "title": w.get("display_name") or "", "year": w.get("publication_year"),
            "venue": src.get("display_name") or "", "doi": doi.lower(), "pmcid": pmcid.group(0) if pmcid else "",
            "authors": [a["author"]["display_name"] for a in (w.get("authorships") or [])[:3] if a.get("author")],
            "abstract": _oa_abstract(w.get("abstract_inverted_index"))}


def _oa_search(query: str, k: int, date_min: str | None, date_max: str | None) -> list[dict]:
    filt = ",".join(f for f in (date_min and f"from_publication_date:{date_min}",
                                date_max and f"to_publication_date:{date_max}") if f)
    params = {"search": query, "per-page": k, "select": OA_FIELDS} | ({"filter": filt} if filt else {})
    d = _get(f"{OPENALEX}/works", params)
    if d is None:  # OpenAlex rejects some punctuation; retry with words only
        d = _get(f"{OPENALEX}/works", params | {"search": " ".join(re.findall(r"[\w.-]+", query))})
    return [_oa_hit(w) for w in (d or {}).get("results", [])]


def _oa_work(pid: str) -> dict | None:
    if re.fullmatch(r"W\d+", pid):
        key = pid
    elif pid.startswith("10."):
        key = f"doi:{pid}"
    elif re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?|[a-z-]+(\.[A-Z]{2})?/\d{7}", pid):
        key = "doi:10.48550/arXiv." + re.sub(r"v\d+$", "", pid)
    else:
        return None
    w = _get(f"{OPENALEX}/works/{key}", {"select": OA_FIELDS})
    return _oa_hit(w) if w else None


# ---- Europe PMC -----------------------------------------------------------------------------

def _epmc_hit(r: dict) -> dict:
    doi = (r.get("doi") or "").lower()
    pid = r.get("pmcid") or doi or (f"PMID:{r['pmid']}" if r.get("pmid") else r.get("id", ""))
    venue = ((r.get("journalInfo") or {}).get("journal") or {}).get("title") or r.get("journalTitle") or \
        ((r.get("bookOrReportDetails") or {}).get("publisher") or "")
    authors = [a.strip() for a in (r.get("authorString") or "").split(",") if a.strip()][:3]
    return {"id": pid, "title": re.sub(r"<[^>]+>", "", r.get("title") or "").rstrip("."), "year": r.get("pubYear"), "venue": venue,
            "doi": doi, "pmcid": r.get("pmcid") or "", "authors": authors,
            "abstract": re.sub(r"<[^>]+>", "", r.get("abstractText") or "")}


def _epmc_json(url: str, params: dict):
    """Europe PMC JSON. v2 asks again, a few times, when an answer comes back without a hit count."""
    d = _get(url, params)
    for attempt in range(4 if V2 else 0):
        if d is not None and "hitCount" in d:
            break
        time.sleep(2 ** attempt * 2)
        d = _get(url, params)
    return d


def _epmc_query(q: str, k: int) -> list[dict]:
    d = _epmc_json(f"{EPMC}/search", {"query": q, "format": "json", "pageSize": k, "resultType": "core"})
    return [_epmc_hit(r) for r in ((d or {}).get("resultList") or {}).get("result", [])]


def _epmc_search(query: str, k: int, date_min: str | None, date_max: str | None) -> list[dict]:
    dates = f" AND FIRST_PDATE:[{date_min or '1000-01-01'} TO {date_max or '3000-01-01'}]" if (date_min or date_max) else ""
    hits = _epmc_query(f"({query}){dates}", k)
    if not hits:  # unbalanced quotes or field syntax in the query
        words = " ".join(re.findall(r"[\w.-]+", query))
        hits = _epmc_query(f"({words}){dates}", k)
    return hits


def _epmc_lookup(pid: str) -> dict | None:
    if m := re.fullmatch(r"(?i)(PMC\d+)", pid):
        q = f"PMCID:{m.group(1).upper()}"
    elif m := re.fullmatch(r"(?i)(?:pmid:)?(\d+)", pid):
        q = f"EXT_ID:{m.group(1)} AND SRC:MED"
    elif pid.startswith("10."):
        q = f'DOI:"{pid}"'
    else:
        return None
    hits = _epmc_query(q, 1)
    return hits[0] if hits else None


def _jats_markdown(xml: str) -> str:
    root = ET.fromstring(xml)
    out = []
    title = root.find(".//article-meta//article-title")
    if title is not None:
        out.append("# " + _text(title))
    abstract = root.find(".//article-meta/abstract")
    if abstract is not None:
        out.append("## Abstract\n\n" + " ".join(_text(c) for c in abstract if c.tag != "title"))

    def walk(el, depth):
        for ch in el:
            if ch.tag == "sec":
                if (t := ch.find("title")) is not None:
                    out.append("#" * min(depth + 2, 6) + " " + _text(t))
                walk(ch, depth + 1)
            elif ch.tag == "p":
                out.append(_text(ch))
            elif ch.tag in ("fig", "table-wrap"):
                label = _text(ch.find("label")) or ("Figure" if ch.tag == "fig" else "Table")
                out.append(f"**{label}.** {_text(ch.find('caption'))}")
                if (tbl := ch.find(".//table")) is not None:
                    out.extend(" | ".join(_text(c) for c in tr) for tr in tbl.iter("tr"))
            elif ch.tag == "fig-group":
                walk(ch, depth)
            elif ch.tag in ("list", "disp-quote", "boxed-text"):
                out.append(_text(ch))

    for part in (root.find("body"), root.find("floats-group")):
        if part is not None:
            walk(part, 0)
    return "\n\n".join(x for x in out if x.strip())


# ---- arXiv ----------------------------------------------------------------------------------

_arxiv_lock = threading.Lock()
_arxiv_last = [0.0]
ATOM = {"a": "http://www.w3.org/2005/Atom"}
STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on", "or",
        "that", "the", "to", "was", "were", "which", "with", "what", "how", "does", "do"}


def _arxiv_get(url: str, params: dict | None = None) -> str | None:
    with _arxiv_lock:  # one request every 3 seconds, as arXiv asks
        time.sleep(max(0.0, _arxiv_last[0] + 3.1 - time.time()))
        text = _get(url, params, kind="text")
        _arxiv_last[0] = time.time()
    return text


def _arxiv_hits(xml: str | None) -> list[dict]:
    hits = []
    for e in ET.fromstring(xml).findall("a:entry", ATOM) if xml else []:
        url = e.findtext("a:id", "", ATOM)
        if "/abs/" not in url:  # error entries
            continue
        hits.append({"id": re.sub(r"v\d+$", "", url.split("/abs/", 1)[1]),
                     "title": " ".join(e.findtext("a:title", "", ATOM).split()),
                     "year": e.findtext("a:published", "", ATOM)[:4], "venue": "arXiv", "doi": "", "pmcid": "",
                     "authors": [a.findtext("a:name", "", ATOM) for a in e.findall("a:author", ATOM)[:3]],
                     "abstract": " ".join(e.findtext("a:summary", "", ATOM).split())})
    return hits


def _arxiv_search(query: str, k: int, date_min: str | None, date_max: str | None) -> list[dict]:
    # Space-separated terms are OR-ed and ranked by relevance, which suits long agent queries.
    terms = [t for t in re.findall(r'"[^"]+"|[\w.-]+', query) if t.lower() not in STOP]
    q = " ".join(f"all:{t}" for t in terms) or "all:" + query
    if date_min or date_max:
        lo = (date_min or "1900-01-01").replace("-", "") + "0000"
        hi = (date_max or "2999-12-31").replace("-", "") + "2359"
        q = f"({q}) AND submittedDate:[{lo} TO {hi}]"
    return _arxiv_hits(_arxiv_get(ARXIV, {"search_query": q, "max_results": k, "sortBy": "relevance"}))


def _arxiv_lookup(pid: str) -> dict | None:
    hits = _arxiv_hits(_arxiv_get(ARXIV, {"id_list": ARXIV_ID.fullmatch(pid).group(1)}))
    return hits[0] if hits else None


def _arxiv_full_text(pid: str) -> str:
    aid = ARXIV_ID.fullmatch(pid).group(1)
    for url in (f"https://arxiv.org/html/{aid}", f"https://ar5iv.labs.arxiv.org/html/{aid}"):
        page = _arxiv_get(url)
        if page and "ltx_document" in page:
            body = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", page)
            body = re.sub(r"(?i)<h[1-6][^>]*>", "\n\n## ", body)
            body = re.sub(r"(?i)</?(p|div|li|tr|figcaption)[^>]*>", "\n", body)
            text = html.unescape(re.sub(r"<[^>]+>", " ", body))
            text = text[text.find("## "):] if "## " in text else text  # skip the page chrome before the title
            return "\n".join(" ".join(line.split()) for line in text.splitlines() if line.strip())
    return ""


# ---- tools ----------------------------------------------------------------------------------

def _line(h: dict) -> str:
    meta = " · ".join(str(x) for x in (h["year"], h["venue"]) if x)
    by = f" — {', '.join(h['authors'])}" if h["authors"] else ""
    snippet = h["abstract"][:280] + ("…" if len(h["abstract"]) > 280 else "")
    return f"- [{h['id']}] {h['title']} ({meta}){by}" + (f"\n   {snippet}" if snippet else "")


def search_papers(query: str, k: int = 10, date_min: str | None = None, date_max: str | None = None, **_) -> str:
    k = max(1, min(int(k or 10), 25))
    if date_min and date_max and str(date_min) > str(date_max):
        # The harness clamps an agent's dates to the question's window, so asking for an earlier year gives an empty
        # range. Europe PMC ignores such a range and searches all dates; answer as the snapshot servers do (2026-11-26).
        return f'No papers found for query: "{query}" (in the dates given).'
    search = {"epmc": _epmc_search, "openalex": _oa_search, "arxiv": _arxiv_search}
    sources = ["epmc"] if V2 and "epmc" in SOURCES and FIELDS.search(query) else SOURCES
    lists = [f.result() for f in [pool.submit(search[x], query, k, date_min, date_max) for x in sources]]
    hits, seen = [], set()
    for i in range(max(map(len, lists), default=0)):
        for h in [h for hl in lists for h in hl[i:i + 1]]:
            keys = {x for x in (h["doi"], h["pmcid"], h["id"]) if x}
            if keys & seen:
                continue
            seen |= keys
            hits.append(h)
    hits = hits[:k]
    if not hits:
        return f'No papers found for query: "{query}".'
    return f'Top {len(hits)} papers for "{query}":\n\n' + "\n".join(_line(h) for h in hits)


def _resolve(pid: str) -> dict | None:
    pid = pid.strip()
    if "arxiv" in SOURCES and ARXIV_ID.fullmatch(pid) and (h := _arxiv_lookup(pid)):
        return h
    return _epmc_lookup(pid) or _oa_work(pid)


def get_paper(id: str, **_) -> str:
    h = _resolve(id)
    if not h:
        return f"No paper found for id {id}."
    meta = " · ".join(str(x) for x in (", ".join(h["authors"]), h["venue"], h["year"],
                                        h["doi"] and f"DOI {h['doi']}", h["pmcid"]) if x)
    return f"# {h['title']}\n\n{meta}\n\n## Abstract\n\n{h['abstract'] or '(no abstract available)'}"


_texts: dict = {}  # v2: full texts already fetched, newest last


def _fetch(url: str) -> tuple[int, str | None]:
    """v2: (HTTP status, text), with 0 when the server never answered"""
    for attempt in range(4):
        try:
            r = client.get(url, timeout=90)
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        return r.status_code, (r.text if r.status_code == 200 else None)
    return 0, None


def _full_text_v2(id: str) -> str:
    pid = id.strip()
    if m := ARXIV_ID.fullmatch(pid):
        key = m.group(1)
        if key not in _texts:
            _texts[key] = _arxiv_full_text(pid)
    else:
        key = pid.upper() if re.fullmatch(r"(?i)PMC\d+", pid) else ((_resolve(pid) or {}).get("pmcid") or "")
        if not key:
            return f"No open-access full text for {id} in Europe PMC."
        if key not in _texts:
            status, xml = _fetch(f"{EPMC}/{key}/fullTextXML")
            if status == 0:
                return f"Europe PMC did not respond for {id}; try again."
            _texts[key] = _jats_markdown(xml) if xml else ""
    while len(_texts) > 300:
        _texts.pop(next(iter(_texts)))
    return _texts[key] or (f"No full text for {id} on arXiv." if ARXIV_ID.fullmatch(pid)
                           else f"No open-access full text for {id} in Europe PMC.")


def get_full_text(id: str, max_chars: int = 24000, offset: int = 0, **_) -> str:
    pid = id.strip()
    if V2:
        text = _full_text_v2(pid)
        return page(text, max_chars, offset) if not text.startswith(("No ", "Europe PMC did not")) else text
    if "arxiv" in SOURCES and ARXIV_ID.fullmatch(pid):
        text = _arxiv_full_text(pid)
        return page(text, max_chars, offset) if text else f"No full text for {id} on arXiv."
    pmcid = pid.upper() if re.fullmatch(r"(?i)PMC\d+", pid) else ((_resolve(pid) or {}).get("pmcid") or "")
    if not pmcid:
        return f"No open-access full text for {id} in Europe PMC."
    xml = _get(f"{EPMC}/{pmcid}/fullTextXML", kind="text")
    if not xml:
        return f"No open-access full text for {id} in Europe PMC."
    return page(_jats_markdown(xml), max_chars, offset)


def page(text: str, max_chars: int = 24000, offset: int = 0) -> str:
    """Same as page() in release/kit/tomesphere_mcp.py: max_chars of text from offset, saying where it was cut."""
    cap, start = max(1000, int(max_chars or 24000)), max(0, int(offset or 0))
    if start >= len(text):
        return f"offset {start} is past the end ({len(text):,} characters)."
    end = start + cap
    out = text[start:end]
    if start:
        out = f"…(characters {start:,}–{min(end, len(text)):,} of {len(text):,})\n\n" + out
    if end < len(text):
        out += f"\n\n…(cut at {end:,} of {len(text):,} characters; call again with offset={end} for the rest, or raise max_chars)"
    return out


def _epmc_record(pid: str) -> tuple[str, str] | None:
    """(source, id) of a paper in Europe PMC, for its citation endpoints."""
    pid = pid.strip()
    if m := re.fullmatch(r"(?i)(PMC\d+)", pid):
        q = f"PMCID:{m.group(1).upper()}"
    elif m := re.fullmatch(r"(?i)(?:pmid:)?(\d+)", pid):
        return "MED", m.group(1)
    elif pid.lower().startswith("10."):
        q = f'DOI:"{pid}"'
    else:
        return None
    d = _epmc_json(f"{EPMC}/search", {"query": q, "format": "json", "pageSize": 1, "resultType": "lite"})
    r = ((d or {}).get("resultList") or {}).get("result") or []
    return (r[0]["source"], r[0]["id"]) if r else None


def _graph(id: str, kind: str, date_min: str | None, date_max: str | None) -> str:
    rec = _epmc_record(id)
    if not rec:
        return f"No Europe PMC record for {id}."
    lst = "citationList" if kind == "citations" else "referenceList"
    d = _epmc_json(f"{EPMC}/{rec[0]}/{rec[1]}/{kind}", {"format": "json", "pageSize": 1000})
    items = (((d or {}).get(lst) or {}).get(kind[:-1]) or [])
    y0, y1 = int((date_min or "0")[:4]), int((date_max or "9999")[:4])
    rows = [c for c in items if c.get("id") and y0 <= int(c.get("pubYear") or 0 or y0) <= y1]
    if not rows:
        return f"No {kind} found for {id} in Europe PMC" + (" (in the dates given)." if date_min or date_max else ".")
    def cid(c):
        return f"PMID:{c['id']}" if c.get("source") == "MED" else c["id"]
    lines = [f"- [{cid(c)}] {c.get('title') or ''} ({c.get('pubYear') or ''} · {c.get('journalAbbreviation') or c.get('source') or ''})"
             for c in rows[:200]]
    word = "cite" if kind == "citations" else "are cited by"
    return f"{len(rows)} papers {word} {id} (Europe PMC){', showing 200' if len(rows) > 200 else ''}:\n" + "\n".join(lines)


def citations(id: str, date_min: str | None = None, date_max: str | None = None, **_) -> str:
    return _graph(id, "citations", date_min, date_max)


def references(id: str, **_) -> str:
    return _graph(id, "references", None, None)


def _oa_key(pid: str) -> str | None:
    """v2: the OpenAlex lookup key of a paper id"""
    pid = pid.strip()
    if re.fullmatch(r"(?i)PMC\d+", pid):
        return f"pmcid:{pid.upper()}"
    if m := re.fullmatch(r"(?i)(?:pmid:)?(\d+)", pid):
        return f"pmid:{m.group(1)}"
    if re.fullmatch(r"W\d+", pid):
        return pid
    if pid.lower().startswith("10."):
        return f"doi:{pid}"
    if m := ARXIV_ID.fullmatch(pid):
        return "doi:10.48550/arXiv." + m.group(1)
    return None


def _oa_list(filt: str, most: int = 1000) -> list[dict]:
    out, cursor = [], "*"
    while cursor and len(out) < most:
        d = _get(f"{OPENALEX}/works", {"filter": filt, "per-page": 200, "cursor": cursor, "select": OA_FIELDS})
        if not d:
            break
        out += [_oa_hit(w) for w in d.get("results", [])]
        cursor = (d.get("meta") or {}).get("next_cursor")
    return out


def _epmc_rows(id: str, kind: str, date_min: str | None, date_max: str | None) -> list[dict]:
    rec = _epmc_record(id)
    if not rec:
        return []
    lst = "citationList" if kind == "citations" else "referenceList"
    d = _epmc_json(f"{EPMC}/{rec[0]}/{rec[1]}/{kind}", {"format": "json", "pageSize": 1000})
    y0, y1 = int((date_min or "0")[:4]), int((date_max or "9999")[:4])
    return [{"id": f"PMID:{c['id']}" if c.get("source") == "MED" else c["id"], "title": c.get("title") or "",
             "year": c.get("pubYear") or "", "venue": c.get("journalAbbreviation") or c.get("source") or ""}
            for c in (((d or {}).get(lst) or {}).get(kind[:-1]) or [])
            if c.get("id") and y0 <= int(c.get("pubYear") or 0 or y0) <= y1]


def _oa_rows(id: str, kind: str, date_min: str | None, date_max: str | None) -> list[dict]:
    key = _oa_key(id)
    w = _get(f"{OPENALEX}/works/{key}", {"select": "id,referenced_works"}) if key else None
    if not w:
        return []
    wid = w["id"].rsplit("/", 1)[-1]
    if kind == "citations":
        filt = ",".join(f for f in (f"cites:{wid}", date_min and f"from_publication_date:{date_min}",
                                    date_max and f"to_publication_date:{date_max}") if f)
        hits = _oa_list(filt)
    else:
        refs = [r.rsplit("/", 1)[-1] for r in w.get("referenced_works") or []]
        hits = [h for i in range(0, len(refs), 100) for h in _oa_list("openalex:" + "|".join(refs[i:i + 100]))]
    return [{"id": h["id"], "title": h["title"], "year": h["year"] or "", "venue": h["venue"]} for h in hits]


def _graph_v2(id: str, kind: str, date_min: str | None, date_max: str | None) -> str:
    a, b = pool.submit(_epmc_rows, id, kind, date_min, date_max), pool.submit(_oa_rows, id, kind, date_min, date_max)
    rows, seen = [], set()
    for r in a.result() + b.result():  # the same paper from both sources is listed once, by its title
        t = re.sub(r"\W+", "", r["title"].lower())[:80]
        if t and t in seen:
            continue
        seen.add(t)
        rows.append(r)
    if not rows:
        return f"No {kind} found for {id} in Europe PMC or OpenAlex" + (" (in the dates given)." if date_min or date_max else ".")
    lines = [f"- [{r['id']}] {r['title']} ({r['year']} · {r['venue']})" for r in rows[:200]]
    word = "cite" if kind == "citations" else "are cited by"
    return f"{len(rows)} papers {word} {id} (Europe PMC and OpenAlex){', showing 200' if len(rows) > 200 else ''}:\n" + "\n".join(lines)


DISPATCH = {"search_papers": search_papers, "get_paper": get_paper, "get_full_text": get_full_text}
if V2:
    citations = lambda id, date_min=None, date_max=None, **_: _graph_v2(id, "citations", date_min, date_max)  # noqa: E731
    references = lambda id, **_: _graph_v2(id, "references", None, None)  # noqa: E731
if os.environ.get("OPEN_GRAPH"):
    DISPATCH |= {"citations": citations, "references": references}
    TOOLS += [
        {"name": "citations",
         "description": f"Papers that cite the given paper, from Europe PMC's citation data (PubMed, PubMed Central, preprints). "
                        f"Accepts {ID_HELP.split(', an arXiv')[0]}. Optional date_min/date_max (YYYY-MM-DD) keep citing papers "
                        f"published in those years.",
         "inputSchema": {"type": "object", "properties": {
             "id": {"type": "string", "description": "Paper id."},
             "date_min": {"type": "string", "description": "Earliest publication date, YYYY-MM-DD."},
             "date_max": {"type": "string", "description": "Latest publication date, YYYY-MM-DD."}}, "required": ["id"]}},
        {"name": "references",
         "description": "The reference list of the given paper, from Europe PMC. Accepts a PMC ID, PMID:<number> or a DOI.",
         "inputSchema": {"type": "object", "properties": {"id": {"type": "string", "description": "Paper id."}},
                         "required": ["id"]}}]
    if V2:
        TOOLS[-2]["description"] = ("Papers that cite the given paper, from Europe PMC's and OpenAlex's citation data "
                                    f"(all disciplines, including arXiv). Accepts {ID_HELP}. Optional date_min/date_max "
                                    "(YYYY-MM-DD) keep citing papers published in those dates.")
        TOOLS[-1]["description"] = f"The reference list of the given paper, from Europe PMC and OpenAlex. Accepts {ID_HELP}."


class Handler(BaseHTTPRequestHandler):
    def _send(self, body: dict, code: int = 200):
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
    print(f"open toolserver on :{PORT} ({', '.join(SOURCES)})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
