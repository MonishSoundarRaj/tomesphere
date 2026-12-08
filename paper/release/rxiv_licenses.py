"""License of every bioRxiv and medRxiv preprint version, from the public api.biorxiv.org details
endpoint, swept month by month (100 records a page). Keeps doi, version, license, date and the
published journal DOI. Months already in OUT are skipped, so the sweep can be resumed.

    ../sigir2027/bench/.venv/bin/python rxiv_licenses.py raw/rxiv/licenses.jsonl
"""
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Lock

API = "https://api.biorxiv.org/details/{server}/{start}/{end}/{cursor}/json"
KEEP = ("doi", "version", "license", "date", "published", "category", "type")


def get(url: str) -> dict:
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tomesphere-release"}), timeout=120) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(5 * (attempt + 1))
    raise err


def months(first: date, last: date):
    y, m = first.year, first.month
    while (y, m) <= (last.year, last.month):
        nxt = (y + (m == 12), m % 12 + 1)
        end = date(nxt[0], nxt[1], 1).toordinal() - 1
        yield date(y, m, 1).isoformat(), date.fromordinal(end).isoformat()
        y, m = nxt


def main(out: str):
    done = set()
    try:
        done = {(r["server"], r["month"]) for r in map(json.loads, open(out)) if r.get("month_done")}
    except FileNotFoundError:
        pass
    jobs = [(s, a, b) for s, first in (("biorxiv", date(2013, 11, 1)), ("medrxiv", date(2019, 6, 1)))
            for a, b in months(first, date(2026, 9, 30)) if (s, a) not in done]
    print(f"{len(jobs)} server-months to sweep", flush=True)
    lock = Lock()

    def sweep(job):
        server, a, b = job
        cursor, recs = 0, []
        while True:
            d = get(API.format(server=server, start=a, end=b, cursor=cursor))
            coll = d.get("collection") or []
            recs += [{k: c.get(k) for k in KEEP} | {"server": server} for c in coll]
            total = int((d.get("messages") or [{}])[0].get("total") or 0)
            cursor += len(coll)
            if not coll or cursor >= total:
                break
            time.sleep(0.5)
        with lock, open(out, "a") as f:
            for r in recs:
                f.write(json.dumps(r) + "\n")
            f.write(json.dumps({"server": server, "month": a, "month_done": True, "records": len(recs)}) + "\n")
            print(server, a, len(recs), flush=True)

    with ThreadPoolExecutor(3) as ex:
        list(ex.map(sweep, jobs))


if __name__ == "__main__":
    main(sys.argv[1])
