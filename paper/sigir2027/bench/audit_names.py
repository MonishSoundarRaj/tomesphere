"""Adds what each linked identifier in the audit sample refers to, so the judge can see whether a link
is right: gene name and organism (NCBI Gene), compound title (PubChem), disease label (MONDO via EBI
OLS). Writes label (and organism for genes and proteins) into each entity, in place.

    .venv/bin/python audit_names.py logs/audit/sample200.jsonl
"""
import json
import sys
import time
import urllib.parse
import urllib.request


def get(url: str):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "tomesphere-audit"}), timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            err = e
            time.sleep(3 * (attempt + 1))
    raise err


def genes(ids):
    out = {}
    for i in range(0, len(ids), 200):
        d = get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db=gene&retmode=json&id=" + ",".join(ids[i:i + 200]))["result"]
        for g in d.get("uids", []):
            out[g] = {"label": f'{d[g].get("name")} ({d[g].get("description")})', "organism": d[g].get("organism", {}).get("scientificname")}
        time.sleep(0.4)
    return out


def compounds(cids):
    out = {}
    for i in range(0, len(cids), 100):
        d = get("https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/" + ",".join(cids[i:i + 100]) + "/property/Title/JSON")
        for p in d["PropertyTable"]["Properties"]:
            out[str(p["CID"])] = {"label": p.get("Title")}
        time.sleep(0.4)
    return out


def diseases(mondo_ids):
    out = {}
    for m in mondo_ids:
        q = urllib.parse.quote(m if m.startswith("MONDO:") else f"MONDO:{m}")
        d = get(f"https://www.ebi.ac.uk/ols4/api/ontologies/mondo/terms?obo_id={q}")
        terms = d.get("_embedded", {}).get("terms", [])
        out[m] = {"label": terms[0]["label"] if terms else None}
    return out


def main(path: str):
    papers = [json.loads(l) for l in open(path)]
    ents = [(t, e) for p in papers for t, es in p["entities"].items() for e in (es or [])]
    g = genes(sorted({str(e["gene_id"]) for t, e in ents if t in ("genes", "proteins")}))
    c = compounds(sorted({str(e["cid"]) for t, e in ents if t == "chemicals"}))
    d = diseases(sorted({str(e["mondo_id"]) for t, e in ents if t == "diseases" and e.get("mondo_id")}))
    for t, e in ents:
        info = (g.get(str(e.get("gene_id"))) if t in ("genes", "proteins") else
                c.get(str(e.get("cid"))) if t == "chemicals" else
                d.get(str(e.get("mondo_id"))) if t == "diseases" else {"label": e.get("name")})
        e.update(info or {"label": None})
    with open(path, "w") as f:
        for p in papers:
            f.write(json.dumps(p) + "\n")
    missing = sum(e.get("label") is None for _, e in ents)
    print(f"{len(ents)} entities: {len(g)} genes, {len(c)} compounds, {len(d)} diseases looked up; {missing} without a label")


if __name__ == "__main__":
    main(sys.argv[1])
