"""Tokens per paper by access mode (o200k_base): the HTML page, its visible text, the .md and full.md
views from tomesphere.com, and get_paper from the tool server (:7904). In: data/token_sample.tsv
(token_sample.cjs). Out: logs/diag/token_cost.jsonl and a median table.

    .venv/bin/python token_cost.py
"""
import html
import json
import re
import statistics as st
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import tiktoken

SITE = "https://tomesphere.com"
TOOLS = "http://127.0.0.1:7904"
UA = {"User-Agent": "Mozilla/5.0 (compatible; tomesphere-token-study/1.0)"}
enc = tiktoken.get_encoding("o200k_base")
ntok = lambda s: len(enc.encode(s, disallowed_special=()))


def get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""
    except Exception:
        return 0, ""


def visible_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", h))).strip()


def get_paper(pid: str) -> str:
    req = urllib.request.Request(f"{TOOLS}/call", data=json.dumps({"name": "get_paper", "arguments": {"id": pid}}).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return "".join(c.get("text", "") for c in json.load(r).get("content", []))


def measure(row: tuple[str, str]) -> dict:
    src, pid = row
    out = {"source": src, "id": pid}
    code, page = get(f"{SITE}/paper/{pid}")
    out |= {"html_status": code, "html": ntok(page), "html_text": ntok(visible_text(page))}
    for key, path in (("md", f"/paper/{pid}.md"), ("full_md", f"/paper/{pid}/full.md")):
        code, text = get(SITE + path)
        out |= {f"{key}_status": code, key: ntok(text)}
    out["get_paper"] = ntok(get_paper(pid))
    return out


rows = [tuple(l.rstrip("\n").split("\t")) for l in open("data/token_sample.tsv")]
with ThreadPoolExecutor(4) as ex:
    res = list(ex.map(measure, rows))
with open("logs/diag/token_cost.jsonl", "w") as f:
    f.writelines(json.dumps(r) + "\n" for r in res)
ok = [r for r in res if r["html_status"] == r["md_status"] == r["full_md_status"] == 200]
print(f"{len(ok)} of {len(res)} papers with all three pages 200")
cols = ["html", "html_text", "md", "full_md", "get_paper"]
by = defaultdict(list)
for r in ok:
    by[r["source"]].append(r)
print(f"{'source':<10}{'n':>5}" + "".join(f"{c:>11}" for c in cols))
for src, rs in list(by.items()) + [("all", ok)]:
    print(f"{src:<10}{len(rs):>5}" + "".join(f"{st.median(r[c] for r in rs):>11,.0f}" for c in cols))
