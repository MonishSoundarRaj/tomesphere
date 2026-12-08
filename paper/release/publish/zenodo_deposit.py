"""Zenodo record for the release: the card, licenses, checksums, the 10K sample and the code, with a DOI that points
to the full data on the Hugging Face Hub (Zenodo takes at most 50 GB per record). Steps, each run separately:

    python3 publish/zenodo_deposit.py reserve --hf ORG/tomesphere-v2026.08 [--orcid 0000-...]   # private draft + DOI
    python3 publish/zenodo_deposit.py upload                                                   # files into the draft
    python3 publish/zenodo_deposit.py publish                                                  # public, cannot be undone

The token (scopes deposit:write, deposit:actions) is read from ~/.zenodo-token and never printed.
Draft state is kept in publish/zenodo_state.json.
"""
import argparse
import json
import os
import shutil
import urllib.request

API = "https://zenodo.org/api"
HERE = os.path.dirname(os.path.abspath(__file__))
DIST = os.path.join(HERE, "..", "dist")
STATE = os.path.join(HERE, "zenodo_state.json")
TOKEN = open(os.path.expanduser("~/.zenodo-token")).read().strip()


def call(method, url, body=None, ctype="application/json"):
    data = json.dumps(body).encode() if isinstance(body, dict) else body
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": ctype})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read() or b"{}")


def metadata(hf, orcid):
    creator = {"name": "Soundar Raj, Monish", "affiliation": "Tomesphere"}
    if orcid:
        creator["orcid"] = orcid
    return {
        "title": "Tomesphere snapshot v2026.08: 8.6 million arXiv and biomedical papers with full text, citations, "
                 "entity links and vectors",
        "upload_type": "dataset",
        "version": "2026.08",
        "access_right": "open",
        "license": "odc-by-1.0",
        "creators": [creator],
        "keywords": ["scholarly literature", "agentic search", "citation graph", "biomedical entity linking",
                     "arXiv", "PubMed Central", "bioRxiv", "medRxiv", "Model Context Protocol"],
        "description": (
            "<p>A fixed snapshot of 8,589,554 papers from arXiv, PubMed Central, bioRxiv, medRxiv, eLife and "
            "F1000Research in one identifier space: metadata, summaries, full text where the paper's license allows "
            "it, entity and database links, 64.5M citation edges and SPECTER2 and BGE-M3 vectors.</p>"
            f"<p>The full release (137 GB of Parquet) is on the Hugging Face Hub: "
            f"<a href=\"https://huggingface.co/datasets/{hf}\">huggingface.co/datasets/{hf}</a>. This record holds "
            "the dataset card, licenses, SHA256 checksums of every file, a 10,000-paper sample of every table and "
            "the build code.</p><p>Our layers are under ODC-By 1.0; each paper's text keeps its own license, given "
            "per row. Rows derived from ar5iv are under the C-UDA (see the card).</p>"),
        "related_identifiers": [{"identifier": f"https://huggingface.co/datasets/{hf}", "relation": "isSupplementedBy",
                                 "resource_type": "dataset"},
                                {"identifier": "https://tomesphere.com", "relation": "isDocumentedBy"}],
        "prereserve_doi": True,
    }


ap = argparse.ArgumentParser()
ap.add_argument("step", choices=["reserve", "upload", "publish"])
ap.add_argument("--hf")
ap.add_argument("--orcid")
a = ap.parse_args()

if a.step == "reserve":
    assert a.hf, "--hf ORG/name is needed"
    d = call("POST", f"{API}/deposit/depositions", {"metadata": metadata(a.hf, a.orcid)})
    state = {"id": d["id"], "bucket": d["links"]["bucket"], "doi": d["metadata"]["prereserve_doi"]["doi"], "hf": a.hf}
    json.dump(state, open(STATE, "w"), indent=1)
    print("draft", state["id"], "reserved DOI", state["doi"])
elif a.step == "upload":
    state = json.load(open(STATE))
    work = os.path.join(HERE, "zenodo_files")
    os.makedirs(work, exist_ok=True)
    shutil.make_archive(os.path.join(work, "tomesphere-v2026.08-sample"), "zip", DIST, "sample")
    shutil.make_archive(os.path.join(work, "tomesphere-v2026.08-code"), "zip", os.path.join(HERE, "code"))
    files = [os.path.join(DIST, f) for f in ("README.md", "SHA256SUMS", "LICENSE-ODC-By-1.0.txt", "LICENSE-C-UDA-1.0.md")]
    files += [os.path.join(work, f) for f in ("tomesphere-v2026.08-sample.zip", "tomesphere-v2026.08-code.zip")]
    for f in files:
        with open(f, "rb") as fh:
            call("PUT", f"{state['bucket']}/{os.path.basename(f)}", fh.read(), "application/octet-stream")
        print("uploaded", os.path.basename(f), f"{os.path.getsize(f) / 1e6:.1f} MB")
elif a.step == "publish":
    state = json.load(open(STATE))
    d = call("POST", f"{API}/deposit/depositions/{state['id']}/actions/publish")
    print("published", d.get("doi"), d.get("links", {}).get("record_html"))
