"""Shared paths and helpers for building the Tomesphere benchmark (questions over papers of Jan-May 2026)."""
import json
import os
import re
import time

import duckdb
import httpx

HERE = os.path.dirname(os.path.abspath(__file__))
BENCH = os.path.dirname(HERE)
DIST = os.path.abspath(os.path.join(BENCH, "../../release/dist"))
OUT = os.path.join(BENCH, "data", "tomebench")
WINDOW = ("2026-01-01", "2026-05-31")  # the snapshot ends in May 2026; later than the agent models' training data
RELAY = "http://127.0.0.1:7901/client/v4/accounts/YOUR_CF_ACCOUNT_ID/ai/v1/chat/completions"
os.makedirs(OUT, exist_ok=True)


def connect(threads: int = 8) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.sql(f"set threads = {threads}")
    con.sql("set memory_limit = '24GB'")
    con.sql("set enable_progress_bar = false")
    for t in ("papers", "links", "citations", "summaries", "fulltext", "fulltext_arxiv", "entities_llm"):
        con.sql(f"create view {t} as select * from read_parquet('{DIST}/{t}/*.parquet')")
    con.sql(f"create temp table win as select id, source, date, title from papers where date between '{WINDOW[0]}' and '{WINDOW[1]}'")
    return con


def write_jsonl(path: str, rows: list[dict]):
    with open(path + ".tmp", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    os.replace(path + ".tmp", path)


def read_jsonl(path: str) -> list[dict]:
    return [json.loads(line) for line in open(path)] if os.path.exists(path) else []


def get_json(client: httpx.Client, url: str, params: dict | None = None):
    """GET with retries; None on 404 or repeated failure."""
    for attempt in range(5):
        try:
            r = client.get(url, params=params)
        except httpx.HTTPError:
            time.sleep(2 ** attempt)
            continue
        if r.status_code == 200:
            return r.json()
        if r.status_code == 404:
            return None
        time.sleep(2 ** attempt)
    return None


def chat(model: str, messages: list[dict], max_tokens: int = 2000, temperature: float = 0.2, timeout: int = 300,
         reasoning_effort: str | None = None) -> str:
    """One chat completion on Workers AI through the local relay (cf_proxy.py). Reasoning models spend max_tokens
    on reasoning first, so give them room or a lower reasoning_effort."""
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if reasoning_effort:
        body["reasoning_effort"] = reasoning_effort
    for attempt in range(5):
        try:
            r = httpx.post(RELAY, json=body, timeout=timeout)
            if r.status_code == 200:
                msg = r.json()["choices"][0]["message"]
                return msg.get("content") or ""
        except (httpx.HTTPError, KeyError, IndexError):
            pass
        time.sleep(3 * 2 ** attempt)
    return ""


def first_json(text: str):
    """The first JSON object in a model reply, or None."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    s = m.group(0)
    for attempt in (s, re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", s)):  # LaTeX in the reply leaves invalid escapes like \(
        try:
            return json.loads(attempt, strict=False)
        except json.JSONDecodeError:
            continue
    return None
