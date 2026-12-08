"""Preprint -> published-version links for bioRxiv and medRxiv, from their free API
(api.biorxiv.org/pubs). Writes data/preprint_links.tsv: preprint DOI, published DOI, journal,
preprint date, published date. Used to count a preprint and its journal article as the same
paper when scoring, for every search back end alike.

    .venv/bin/python preprint_links.py
"""
import time

import httpx

OUT = "data/preprint_links.tsv"


def harvest(server: str, f) -> int:
    n = 0
    with httpx.Client(timeout=120) as c:
        for year in range(2013, 2027):
            cursor = 0
            while True:
                url = f"https://api.biorxiv.org/pubs/{server}/{year}-01-01/{year}-12-31/{cursor}"
                for attempt in range(8):
                    try:
                        r = c.get(url)
                        if r.status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(5 * (attempt + 1))
                else:
                    raise RuntimeError(f"gave up on {url}")
                rows = r.json().get("collection") or []
                for x in rows:
                    f.write("\t".join(str(x.get(k) or "") for k in (
                        "preprint_doi", "published_doi", "published_journal", "preprint_date", "published_date")) + "\n")
                n += len(rows)
                if len(rows) < 100:
                    break
                cursor += len(rows)
                time.sleep(0.3)
            print(f"{server} {year}: {n:,} links so far", flush=True)
    return n


if __name__ == "__main__":
    with open(OUT, "w") as f:
        total = harvest("biorxiv", f) + harvest("medrxiv", f)
    print(f"done: {total:,} links -> {OUT}")
