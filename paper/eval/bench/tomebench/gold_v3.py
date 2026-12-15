"""Registry gold v3: gold v2 (tomebench/gold_v2.py) without the papers that only contain a string looking like a PDB
id. The released links table and the full-text pattern links took any standalone four-character token of the PDB id
shape, so v2 held papers that say "cluster 1and 2", "Fig. 5Two-dimensional", "chromosome 1p31", antibody clone
"145-2C11", "5hmC" or "1000 Genomes (1KGP)" (found when Claude Sonnet 5.5 declined to answer those questions,
2026-11-24). Trial ids (NCT + 8 digits) cannot collide with text this way.

A PDB gold paper is kept when tomebench/pdb_gold_audit.py finds a PDB cue (PDB, Protein Data Bank, RCSB, wwPDB,
accession, an rcsb.org / PDBe link) within 150 characters of a standalone mention, with the overrides below, which come
from reading every other mention by hand (logs/diag/tb_pdb_gold_audit.txt has the counts). A question left with no gold
paper is dropped: no paper in the collection cites that entry.

    .venv/bin/python tomebench/gold_v3.py | tee logs/diag/tb_gold_v3.txt
Writes data/tomebench/registry_gold_v3.json: question id -> gold v3 (sorted release ids); dropped questions are absent.
"""
import json
import os

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "tomebench")

# No PDB cue nearby, but read by hand as citing the entry (docking-target tables, "TEAD (5DQ8)", "IBV (6cv0)",
# "co-crystallised ligand in 4DKL", lists of structures in crystallography papers).
CITES = {("pdb-4LU5", "PMC12808477"), ("pdb-6KZB", "PMC13026756"), ("pdb-3RD5", "PMC12899252"),
         ("pdb-3RD5", "PMC12938138"), ("pdb-5DQ8", "PMC12856895"), ("pdb-2FG0", "PMC12899252"),
         ("pdb-2FG0", "PMC12938138"), ("pdb-6CV0", "PMC13061240"), ("pdb-4Y72", "PMC12926945"),
         ("pdb-4Y72", "PMC13095248"), ("pdb-6A93", "PMC13095248"), ("pdb-1AQD", "PMC12882445"),
         ("pdb-5FSA", "PMC13184180"), ("pdb-2C9V", "PMC12945668"), ("pdb-4JF4", "PMC13030396"),
         ("pdb-4DKL", "PMC12951310"), ("pdb-8TQD", "PMC12759265"), ("pdb-8TQD", "PMC12894414"),
         ("pdb-8TQD", "PMC12970217"), ("pdb-4EKL", "PMC12827101"), ("pdb-4EKL", "PMC12894414"),
         ("pdb-4GV1", "PMC12856895"), ("pdb-4JSV", "PMC12788648"), ("pdb-5GWK", "PMC13028858"),
         # the author's hand check (2026-12-13, release/pdb_hand_check.py) found one more: "pdb entry: 7RFS" in the
         # PMC text, which the release does not hold (no full text), so the audit saw only the abstract
         ("pdb-7RFS", "PMC13133898")}
# A PDB cue nearby, but the mention is something else: 5-hydroxymethylcytosine in a paper that also cites PDB entries.
NOT_CITES = {("pdb-5HMC", "PMC12923530")}


def main():
    v2 = json.load(open(f"{DATA}/registry_gold_v2.json"))
    audit = json.load(open(f"{DATA}/pdb_gold_audit.json"))
    out, removed, dropped = {}, 0, []
    for qid, gold in v2.items():
        if qid in audit:
            keep = [p for p in gold if ((audit[qid][p] == "strict" or (qid, p) in CITES) and (qid, p) not in NOT_CITES)]
            removed += len(gold) - len(keep)
            gold = keep
        if gold:
            out[qid] = sorted(gold)
        else:
            dropped.append(qid)
    json.dump(out, open(f"{DATA}/registry_gold_v3.json", "w"), indent=0)
    n_pdb = sum(1 for q in out if q.startswith("pdb-"))
    print(f"gold v3: {len(out)} questions ({len(out) - n_pdb} trial, {n_pdb} PDB); {removed} PDB gold papers removed; "
          f"{len(dropped)} questions dropped: {' '.join(dropped)}")


if __name__ == "__main__":
    main()
