"""Map paper ids (arXiv, PMC, DOI, PMID) to Semantic Scholar corpus ids, as the benchmark scorer
does, with a cache on disk and retries until every request has an answer: the keyless batch
API rate-limits often, and a dropped request must not count as "target not found"."""
import json
import os
import time

import httpx

from tome_agent import _s2_id

CACHE = os.path.join(os.path.dirname(__file__), "logs", "diag", "s2_map.json")


def corpus_ids(ids: list[str]) -> dict[str, str]:
    cache = json.load(open(CACHE)) if os.path.exists(CACHE) else {}
    todo = [i for i in dict.fromkeys(ids) if i not in cache]
    want = {i: _s2_id(i) for i in todo}
    for i in [i for i, s in want.items() if not s]:
        cache[i] = ""  # not an id form Semantic Scholar knows
    keys = [i for i, s in want.items() if s]
    with httpx.Client(timeout=60) as c:
        for n in range(0, len(keys), 400):
            chunk = keys[n:n + 400]
            for attempt in range(30):
                r = c.post("https://api.semanticscholar.org/graph/v1/paper/batch", params={"fields": "corpusId"},
                           json={"ids": [want[k] for k in chunk]})
                if r.status_code == 200:
                    for k, hit in zip(chunk, r.json()):
                        cache[k] = str(hit["corpusId"]) if hit and hit.get("corpusId") else ""
                    break
                time.sleep(min(60, 3 * (attempt + 1)))
            else:
                raise RuntimeError(f"Semantic Scholar kept refusing ids {n}-{n + len(chunk)}")
            json.dump(cache, open(CACHE, "w"))
            time.sleep(1.5)
    return {i: cache[i] for i in ids if cache.get(i)}
