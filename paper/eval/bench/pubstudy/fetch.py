"""Can an automated client read open-access papers on the publishers' own sites?

For every paper in sample.tsv, resolve the DOI with the doi.org handle API (or build the
repository URL), then fetch the page twice with a plain HTTP client: once with a browser
user agent and once with a self-identified research bot user agent. One thread per site,
at least DELAY seconds between requests to the same host (15 s for arXiv, as its robots
file asks), and robots.txt is honored for both clients.

    ../.venv/bin/python -I fetch.py      # in: sample.tsv   out: results.jsonl
"""
import html
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor

import tiktoken

DELAY = float(os.environ.get("DELAY", 3.0))  # seconds between requests to one host
HOST_DELAY = {"arxiv.org": 15.0, "doi.org": 0.3}
BOT_TOKEN = "tomesphere-research"
CLIENTS = {
    "browser": {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    },
    "bot": {
        "User-Agent": f"Mozilla/5.0 (compatible; {BOT_TOKEN}/1.0; publisher access study)",
        "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
    },
}
CHALLENGE = re.compile(
    r"just a moment|cf-chl|challenge-platform|client challenge|captcha|are you a robot|unusual traffic|"
    r"access denied|request unsuccessful|incapsula|perimeterx|px-captcha|enable javascript and cookies|"
    r"verify you are human|bot protection|preparing to download", re.I)

enc = tiktoken.get_encoding("o200k_base")
ntok = lambda s: len(enc.encode(s, disallowed_special=()))
last_hit: dict[str, float] = {}
robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
robots_status: dict[str, int] = {}
lock = threading.Lock()


def wait_for(host: str) -> None:
    while True:
        with lock:
            now = time.time()
            due = last_hit.get(host, 0) + HOST_DELAY.get(host, DELAY)
            if now >= due:
                last_hit[host] = now
                return
        time.sleep(due - now)


def get(url: str, headers: dict) -> tuple[int, str, str]:
    wait_for(urllib.parse.urlsplit(url).hostname or "")
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(3_000_000).decode("utf-8", "replace"), r.geturl()
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200_000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body, e.url or url
    except Exception as e:
        return 0, f"{type(e).__name__}: {e}", url


def allowed(url: str) -> bool:
    """robots.txt per RFC 9309: a 4xx answer means no rules (allow), a 5xx or network error
    means disallow, and a 200 that is an HTML page (a bot check) carries no rules."""
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    with lock:
        known = host in robots
    if not known:
        rp = urllib.robotparser.RobotFileParser()
        code, text, _ = get(f"{parts.scheme}://{host}/robots.txt", CLIENTS["bot"])
        if code == 200 and not re.search(r"(?i)<html|<!doctype", text[:2000]):
            rp.parse(text.splitlines())
            if (d := rp.crawl_delay(BOT_TOKEN)) and float(d) > HOST_DELAY.get(host, DELAY):
                HOST_DELAY[host] = float(d)
        elif code == 0 or code >= 500:
            rp.disallow_all = True
        else:
            rp.allow_all = True
        with lock:
            robots[host] = rp
            robots_status[host] = code
    return robots[host].can_fetch(BOT_TOKEN, url)


def resolve(doi: str) -> str | None:
    wait_for("doi.org")
    try:
        with urllib.request.urlopen(f"https://doi.org/api/handles/{urllib.parse.quote(doi)}?type=URL", timeout=30) as r:
            vals = json.load(r).get("values") or []
        return next((v["data"]["value"] for v in vals if v.get("type") == "URL"), None)
    except Exception:
        return None


def visible_text(h: str) -> str:
    h = re.sub(r"(?is)<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", h)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", h))).strip()


def words(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def classify(code: int, body: str, title: str) -> tuple[str, dict]:
    text = visible_text(body) if body else ""
    tw, bw = words(title)[:8], " ".join(words(text))
    title_found = bool(tw) and " ".join(tw) in bw
    info = {"text_tokens": ntok(text), "html_tokens": ntok(body), "title_found": title_found,
            "challenge_marker": bool(CHALLENGE.search(body[:200_000]))}
    if code == 200 and title_found:
        return "article", info
    if code in (401, 403, 429, 503) or info["challenge_marker"]:
        return "blocked", info
    if code == 200:
        return "other", info  # loaded, but not the article (interstitial, redirect page, error page)
    return "error", info


def page_url(pub: str, doi: str, pid: str) -> str | None:
    if pub == "arXiv":
        return f"https://arxiv.org/abs/{pid}"
    if pub == "PMC":
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{pid}/"
    if pub in ("bioRxiv", "medRxiv"):  # the DOI handles point at /lookup/, which robots.txt disallows
        return f"https://www.{pub.lower()}.org/content/{doi}"
    return resolve(doi) if doi else None


def run_site(pub: str, rows: list[tuple[str, str, str]], out, out_lock) -> None:
    for doi, pid, title in rows:
        url = page_url(pub, doi, pid)
        base = {"publisher": pub, "doi": doi, "id": pid, "url": url}
        if url and allowed(url) is not None:
            base["robots_status"] = robots_status.get(urllib.parse.urlsplit(url).hostname or "")
        if not url:
            recs = [base | {"client": c, "outcome": "unresolved"} for c in CLIENTS]
        elif not allowed(url):
            recs = [base | {"client": c, "outcome": "robots_disallow"} for c in CLIENTS]
        else:
            recs = []
            for client in random.sample(list(CLIENTS), 2):  # random order, so neither client always goes first
                code, body, final = get(url, CLIENTS[client])
                # Elsevier DOIs land on linkinghub, an interstitial that names the article URL.
                if "linkinghub.elsevier.com" in final and (m := re.search(r'name="redirectURL"[^>]*value="([^"]+)"', body)):
                    code, body, final = get(urllib.parse.unquote(m.group(1)), CLIENTS[client])
                outcome, info = classify(code, body, title)
                recs.append(base | {"client": client, "status": code, "final_url": final, "outcome": outcome} | info)
        with out_lock:
            for r in recs:
                out.write(json.dumps(r) + "\n")
            out.flush()


def main() -> None:
    by_pub: dict[str, list] = {}
    for line in open(os.environ.get("SAMPLE", "sample.tsv")):
        pub, doi, pid, title = line.rstrip("\n").split("\t")
        by_pub.setdefault(pub, []).append((doi, pid, title))
    if limit := int(os.environ.get("LIMIT", 0)):  # LIMIT=2 for a quick check
        by_pub = {p: r[:limit] for p, r in by_pub.items()}
    out_lock = threading.Lock()
    with open(os.environ.get("OUT", "results.jsonl"), "w") as out, ThreadPoolExecutor(len(by_pub)) as ex:
        list(ex.map(lambda p: run_site(p, by_pub[p], out, out_lock), by_pub))
    print("done")


if __name__ == "__main__":
    main()
