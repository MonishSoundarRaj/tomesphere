"""Audit of the PDB registry questions' gold (v2): does each gold paper's text cite the PDB entry, or only contain a
string that looks like its id ("cluster 1and 2", "Fig. 3Fig. 4", antibody clone 145-2C11)? A mention counts when the
id stands alone (no letter, digit or hyphen next to it) and a PDB cue (PDB, Protein Data Bank, RCSB, wwPDB, PDBe, PDBj,
accession, or an rcsb.org / ebi.ac.uk/pdbe link) is within 150 characters; "loose" also accepts structure words
(crystal / cryo-EM / NMR structure, structure of, coordinates, template, docking).

    .venv/bin/python tomebench/pdb_gold_audit.py | tee logs/diag/tb_pdb_gold_audit.txt
Writes data/tomebench/pdb_gold_audit.json: question id -> {paper id: "strict" | "loose" | "none" | "no text"}.
"""
import glob
import json
import os
import re
import sys

import duckdb

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data", "tomebench")
DIST = os.path.abspath(os.path.join(HERE, "../../../release/dist"))
STRICT = re.compile(r"\bPDB|Protein Data Bank|RCSB|wwPDB|accession|rcsb\.org|ebi\.ac\.uk/pdbe", re.I)
LOOSE = re.compile(r"(crystal|cryo-?EM|NMR|X-ray|solved|resolved)\s+structures?|structures? of|coordinates|template|docking|"
                   r"homology model", re.I)


def label(text: str, rec: str) -> str:
    best = "none"
    for m in re.finditer(rf"(?<![A-Za-z0-9-]){re.escape(rec)}(?![A-Za-z0-9-])", text, re.I):
        ctx = text[max(0, m.start() - 150): m.end() + 150]
        if STRICT.search(ctx):
            return "strict"
        if LOOSE.search(ctx):
            best = "loose"
    return best


def main():
    qs = [json.loads(line) for line in open(f"{DATA}/registry.jsonl")]
    gold = json.load(open(f"{DATA}/registry_gold_v2.json"))
    pdb = [q for q in qs if q["kind"] == "pdb"]
    pids = sorted({p for q in pdb for p in gold[q["id"]]})
    con = duckdb.connect()
    con.execute("create table want(id varchar)")
    con.executemany("insert into want values (?)", [(p,) for p in pids])
    files = sorted(glob.glob(f"{DIST}/fulltext/*.parquet")) + sorted(glob.glob(f"{DIST}/fulltext_arxiv/*.parquet"))
    text = dict(con.execute(f"""select f.id, concat_ws(' ', f.title, f.abstract, f.body_md, f.tables::varchar, f.figures::varchar)
                                from read_parquet({files!r}) f join want using (id)""").fetchall())
    for pid, t in con.execute(f"""select p.id, concat_ws(' ', p.title, p.abstract) from read_parquet('{DIST}/papers/*.parquet') p
                                  join want using (id)""").fetchall():
        text.setdefault(pid, t)
    out, counts = {}, {"strict": 0, "loose": 0, "none": 0, "no text": 0}
    for q in pdb:
        rec = q["record_id"]
        out[q["id"]] = {p: (label(text[p], rec) if text.get(p) else "no text") for p in gold[q["id"]]}
        for v in out[q["id"]].values():
            counts[v] += 1
    json.dump(out, open(f"{DATA}/pdb_gold_audit.json", "w"), indent=0)
    print(f"{len(pdb)} PDB questions, {sum(len(v) for v in out.values())} gold papers: {counts}")
    keep = {k: [p for p, v in d.items() if v in ("strict", "loose")] for k, d in out.items()}
    print("questions with no supported gold paper (strict or loose):", sum(1 for v in keep.values() if not v))
    print("questions with some gold removed:", sum(1 for k, v in keep.items() if 0 < len(v) < len(out[k])))
    print("\nper question (strict / loose / none / no text):")
    for q in pdb:
        d = out[q["id"]]
        c = [sum(1 for v in d.values() if v == x) for x in ("strict", "loose", "none", "no text")]
        print(f"  {q['id']:10} {c[0]:3} {c[1]:3} {c[2]:3} {c[3]:3}")


if __name__ == "__main__":
    sys.exit(main())
