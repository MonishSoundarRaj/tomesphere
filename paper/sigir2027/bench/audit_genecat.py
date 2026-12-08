"""Splits the gene and protein links that the judge marked wrong_concept into two kinds, which need
different fixes: the same gene in another organism (e.g. a rat study linked to the human gene) or a
different gene altogether (e.g. ERK linked to EPHB2).

    .venv/bin/python audit_genecat.py logs/audit/sample200.jsonl logs/audit/judge_glm-5.3.jsonl logs/audit/genecat_glm-5.3.jsonl
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor

from audit_judge import call, entity_items

MODEL = "@cf/zai-org/glm-5.3"
PROMPT = """A gene or protein mention in a paper was linked to an NCBI Gene record. The link is known to be wrong.
Decide which kind of error it is:
  other_organism: the record is the same gene (an ortholog or the same named gene) but from a different organism
    than the one the paper studies.
  other_gene: the record is a different gene or protein than the one the paper means (a symbol collision, a wrong
    expansion of an abbreviation, a gene family resolved to an unrelated member, or a non-gene).

Title: {title}
Abstract: {abstract}

Mention: "{mention}"
Linked record: {label}, organism {organism}

Return ONLY JSON: {{"kind": "other_organism|other_gene", "meant": "the gene the paper means, short"}}"""


def main(sample: str, judge: str, out: str):
    papers = {json.loads(l)["id"]: json.loads(l) for l in open(sample)}
    jobs = []
    for r in map(json.loads, open(judge)):
        if "verdict" not in r:
            continue
        p = papers[r["id"]]
        ents = entity_items(p["entities"])
        for e in r["verdict"].get("entities", []):
            i = int(e["item"][1:]) - 1
            if i < len(ents) and ents[i][0] in ("genes", "proteins") and e.get("verdict") == "wrong_concept":
                jobs.append((p, e["item"], ents[i]))
    print(f"{len(jobs)} wrong gene/protein links to classify", flush=True)

    def one(job):
        p, item, (t, ent) = job
        res = call(MODEL, PROMPT.format(title=p["title"], abstract=p["abstract"], mention=ent.get("mention"),
                                        label=ent.get("label"), organism=ent.get("organism")), system=None)
        return {"id": p["id"], "item": item, "type": t, "mention": ent.get("mention"), "label": ent.get("label"),
                "organism": ent.get("organism"), **res}

    with ThreadPoolExecutor(6) as ex, open(out, "w") as f:
        for rec in ex.map(one, jobs):
            f.write(json.dumps(rec) + "\n")
    kinds = [json.loads(l).get("verdict", {}).get("kind") for l in open(out)]
    print({k: kinds.count(k) for k in set(kinds)})


if __name__ == "__main__":
    main(*sys.argv[1:4])
