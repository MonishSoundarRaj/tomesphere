"""Uploads dist/ to the Hugging Face Hub as a public dataset. Run only after the user says "post".

    ../sigir2027/bench/.venv/bin/python publish/hf_upload.py ORG/tomesphere-v2026.08 --check   # nothing sent
    ../sigir2027/bench/.venv/bin/python publish/hf_upload.py ORG/tomesphere-v2026.08 --code-url URL --doi DOI

Needs a write token for the org, stored by `hf auth login` (never printed here). The upload is resumable:
run the same command again after an interruption.
"""
import argparse
import glob
import os
import re

from huggingface_hub import HfApi

ap = argparse.ArgumentParser()
ap.add_argument("repo_id")
ap.add_argument("--dist", default="dist")
ap.add_argument("--code-url")
ap.add_argument("--doi")
ap.add_argument("--check", action="store_true", help="fill the card and list what would be sent, upload nothing")
a = ap.parse_args()

api = HfApi()
me = api.whoami()
orgs = [o["name"] for o in me.get("orgs", [])]
org = a.repo_id.split("/")[0]
print(f"logged in as {me['name']}; orgs: {orgs}")
assert org == me["name"] or org in orgs, f"the token's account cannot write to {org}"

card_path = f"{a.dist}/README.md"
card = open(card_path).read()
card = card.replace("TODO/tomesphere-v2026.08", a.repo_id)
if a.code_url:
    card = card.replace("code repository: TODO URL", f"code repository: {a.code_url}")
if a.doi:
    card = card.replace("Hugging Face.", f"Hugging Face (DOI: [{a.doi}](https://doi.org/{a.doi})).", 1)
open(card_path, "w").write(card)
left = [l.strip() for l in card.split("\n") if "TODO" in l]
print("card TODOs left:", left or "none")

files = [p for p in glob.glob(f"{a.dist}/**/*", recursive=True) if os.path.isfile(p) and "/.cache/" not in p]
size = sum(os.path.getsize(p) for p in files)
print(f"{len(files)} files, {size / 1e9:.1f} GB")
if a.check:
    raise SystemExit(0)
if any(re.search(r"Maintenance\.\*\* TODO", l) for l in card.split("\n")):
    print("note: the maintenance line is still TODO")

api.create_repo(a.repo_id, repo_type="dataset", private=False, exist_ok=True)
api.upload_large_folder(repo_id=a.repo_id, repo_type="dataset", folder_path=a.dist, ignore_patterns=["*.tmp", "_offline/**", "*.parquet.tmp"])
print(f"done: https://huggingface.co/datasets/{a.repo_id}")
