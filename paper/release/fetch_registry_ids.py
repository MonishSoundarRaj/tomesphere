"""Full id lists of the two registries that text links are checked against:

  raw/registry_ids/nct_ids.txt   every ClinicalTrials.gov study (API v2, fields=NCTId, 1000 per page)
  raw/registry_ids/pdb_ids.txt   every current and removed PDB entry (RCSB holdings API)

    ../sigir2027/bench/.venv/bin/python -u fetch_registry_ids.py
"""
import os
import time

import httpx

OUT = "raw/registry_ids"
os.makedirs(OUT, exist_ok=True)
c = httpx.Client(timeout=120, headers={"User-Agent": "tomesphere-release/1.0"})


def get(url, params=None):
    for attempt in range(6):
        try:
            r = c.get(url, params=params)
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"failed: {url} {params}")


pdb = set(get("https://data.rcsb.org/rest/v1/holdings/current/entry_ids"))
pdb |= set(get("https://data.rcsb.org/rest/v1/holdings/removed/entry_ids"))
with open(f"{OUT}/pdb_ids.txt", "w") as f:
    f.write("\n".join(sorted(x.upper() for x in pdb)) + "\n")
print("pdb", len(pdb), flush=True)

nct, token = [], None
while True:
    params = {"fields": "NCTId", "pageSize": 1000}
    if token:
        params["pageToken"] = token
    d = get("https://clinicaltrials.gov/api/v2/studies", params)
    nct += [s["protocolSection"]["identificationModule"]["nctId"] for s in d.get("studies", [])]
    token = d.get("nextPageToken")
    if len(nct) % 50000 < 1000:
        print("nct", len(nct), flush=True)
    if not token:
        break
    time.sleep(0.3)
with open(f"{OUT}/nct_ids.txt", "w") as f:
    f.write("\n".join(sorted(set(nct))) + "\n")
print("nct", len(set(nct)), "done", flush=True)
