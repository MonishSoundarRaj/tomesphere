"""After the 2026-11-29 PMC upload: does the hosted get_full_text now return each read question's gold paper in full,
with the evidence sentence in it? Runs on the app box against its tool server (stdlib only).

    python3 hosted_text_check.py data/tomebench/read.jsonl http://127.0.0.1:7904 > hosted_text_check.json
"""
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def call(url: str, pid: str) -> str:
    body = json.dumps({"name": "get_full_text", "arguments": {"id": pid, "max_chars": 2000000}}).encode()
    req = urllib.request.Request(f"{url}/call", body, {"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return "".join(c.get("text", "") for c in json.load(r).get("content", []))


def main():
    path, url = sys.argv[1], sys.argv[2]
    qs = [json.loads(line) for line in open(path)]

    def one(q):
        pid = q["gold"][0]
        try:
            text = call(url, pid)
        except Exception as e:  # noqa: BLE001
            return [q["id"], pid, -1, None, str(e)[:100]]
        ev = norm(q.get("evidence") or "")[:80]
        # /api/paper-md adds a "## Full text" section only when it has the body
        return [q["id"], pid, len(text), bool(ev) and ev in norm(text), "" if "## Full text" in text else "summary"]

    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(one, qs))
    json.dump(rows, sys.stdout)
    n = len(rows)
    found = sum(1 for r in rows if r[3])
    summ = [r for r in rows if r[4] == "summary"]
    err = [r for r in rows if r[2] < 0]
    print(f"\n{n} questions; evidence found in returned text: {found}; summary only: {len(summ)}; errors: {len(err)}",
          file=sys.stderr)
    for r in summ[:20] + err[:10]:
        print(r, file=sys.stderr)


if __name__ == "__main__":
    main()
