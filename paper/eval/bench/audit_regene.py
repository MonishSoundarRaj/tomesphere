"""Second round of the audit for gene and protein links only, after the organism-aware re-linking
(../../release/fix_genes.py). Builds a copy of the sample whose entities are just the re-linked gene and
protein links (labelled from NCBI Gene), for audit_judge.py, and compares them with the first round:
how many links the judge called wrong were corrected or dropped, and how many correct ones were lost.

    .venv/bin/python audit_regene.py prepare logs/audit/sample200.jsonl ../../release/out/genes_fixed.parquet logs/audit/sample200_genes_fixed.jsonl
    .venv/bin/python audit_regene.py compare logs/audit/sample200.jsonl logs/audit/judge_glm-5.3.jsonl logs/audit/sample200_genes_fixed.jsonl
"""
import json
import sys
from collections import Counter

import duckdb

from audit_judge import entity_items
from audit_names import genes as gene_labels


def prepare(sample: str, fixed: str, out: str):
    papers = [json.loads(l) for l in open(sample)]
    ids = [p["id"] for p in papers]
    rows = duckdb.sql(f"select id, type, mention, concept_id, organism, how from '{fixed}' where id in (select unnest($ids))",
                      params={"ids": ids}).fetchall()
    labels = gene_labels(sorted({r[3].split(":")[1] for r in rows}))
    by_id = {}
    for pid, t, mention, concept, organism, how in rows:
        g = concept.split(":")[1]
        by_id.setdefault(pid, {"genes": [], "proteins": []})[t + "s"].append(
            {"mention": mention, "gene_id": g, "how": how, **labels.get(g, {"label": None})})
    with open(out, "w") as f:
        for p in papers:
            # statements blanked so the judge sees only the gene and protein links
            f.write(json.dumps({**p, "tldr": None, "contribution": None, "findings": [],
                                "entities": by_id.get(p["id"], {"genes": [], "proteins": []})}) + "\n")
    print(f"{len(rows)} re-linked gene/protein links in {len(by_id)} of {len(papers)} papers -> {out}")


def compare(sample: str, judge: str, fixed_sample: str):
    papers = {json.loads(l)["id"]: json.loads(l) for l in open(sample)}
    fixed = {json.loads(l)["id"]: json.loads(l) for l in open(fixed_sample)}
    verdicts = {r["id"]: r["verdict"] for r in map(json.loads, open(judge)) if "verdict" in r}
    c = Counter()
    for pid, p in papers.items():
        if pid not in verdicts:
            continue
        ents = entity_items(p["entities"])
        v = {e["item"]: e.get("verdict") for e in verdicts[pid].get("entities", [])}
        new = {(t, e["mention"]): e["gene_id"] for t, e in entity_items(fixed[pid]["entities"])}
        for i, (t, e) in enumerate(ents):
            if t not in ("genes", "proteins"):
                continue
            first = "correct" if v.get(f"E{i + 1}") == "correct" else "wrong"
            g = new.get((t, e["mention"]))
            after = "dropped" if g is None else "same" if str(g) == str(e["gene_id"]) else "changed"
            c[(first, after)] += 1
    for k, n in sorted(c.items()):
        print(f"first round {k[0]:7}  after fix {k[1]:7}  {n}")


if __name__ == "__main__":
    {"prepare": prepare, "compare": compare}[sys.argv[1]](*sys.argv[2:])
