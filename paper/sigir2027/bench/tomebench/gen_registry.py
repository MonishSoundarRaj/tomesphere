"""Registry questions: find every Jan-May 2026 paper that cites a given clinical trial or PDB entry.

The answer set is the set of window papers whose text cites the record's identifier (links table, exact identifiers
checked against the issuing registry when the snapshot was built). The question describes the record from its
registry entry (ClinicalTrials.gov API v2, RCSB PDB Data API) and never gives the identifier.

    .venv/bin/python -u tomebench/gen_registry.py | tee logs/console/tomebench_gen_registry.txt
"""
import random
from concurrent.futures import ThreadPoolExecutor

import httpx

from common import OUT, WINDOW, connect, get_json, write_jsonl

N_TRIAL, N_PDB = 200, 100
SEED = 20261122
client = httpx.Client(timeout=40, headers={"User-Agent": "tomesphere-benchmark (research; one request per record)"})


def candidates(con, kind: str, n: int) -> list[dict]:
    rows = con.sql(f"""
        with w as (select distinct l.target, l.id from links l join win using (id) where l.kind = '{kind}'),
             g as (select target, list(id order by id) ids from w group by target having count(*) between 2 and 10),
             a as (select target, count(distinct id) n_all from links where kind = '{kind}' group by target)
        select target, ids, n_all from g join a using (target) order by target""").fetchall()
    rnd = random.Random(SEED + len(kind))
    # stratify by answer-set size so that sets of 2, 3-4 and 5-10 papers are all represented
    bins = {"2": [], "3-4": [], "5-10": []}
    for t, ids, n_all in rows:
        bins["2" if len(ids) == 2 else "3-4" if len(ids) <= 4 else "5-10"].append({"target": t, "gold": ids, "n_all": n_all})
    want = {"2": int(n * 0.4), "3-4": int(n * 0.35), "5-10": n - int(n * 0.4) - int(n * 0.35)}
    out = []
    for b, xs in bins.items():
        rnd.shuffle(xs)
        out += [dict(x, size_bin=b) for x in xs[:want[b] * 2]]  # twice as many, as some records lack metadata
    print(f"{kind}: {len(rows):,} records cited by 2-10 window papers; bins", {b: len(x) for b, x in bins.items()}, flush=True)
    return out


def trial_text(rec: dict) -> dict | None:
    ps = (rec or {}).get("protocolSection") or {}
    ident, design = ps.get("identificationModule", {}), ps.get("designModule", {})
    conds = (ps.get("conditionsModule") or {}).get("conditions") or []
    ivs = [i.get("name") for i in (ps.get("armsInterventionsModule") or {}).get("interventions") or [] if i.get("name")]
    sponsor = ((ps.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}).get("name")
    start = ((ps.get("statusModule") or {}).get("startDateStruct") or {}).get("date", "")[:4]
    title = ident.get("briefTitle")
    if not (title and conds and sponsor):
        return None
    phases = [p.replace("PHASE", "phase ").replace("EARLY_", "early ").lower() for p in design.get("phases") or [] if p != "NA"]
    kind = {"INTERVENTIONAL": "trial", "OBSERVATIONAL": "observational study",
            "EXPANDED_ACCESS": "expanded-access program"}.get(design.get("studyType") or "", "study")
    alloc = ((design.get("designInfo") or {}).get("allocation") or "").lower().replace("_", "-")
    desc = " ".join(x for x in ("/".join(phases), "randomized" if alloc == "randomized" else "", kind) if x)
    what = (f" of {', '.join(ivs[:3])}" if ivs else "") + f" in {', '.join(conds[:3])}"
    acro = f" ({ident['acronym']})" if ident.get("acronym") and ident["acronym"].lower() not in title.lower() else ""
    art = "an" if desc[0] in "aeiou" else "a"
    text = (f'the clinical trial "{title}"{acro}: {art} {desc}{what}, sponsored by {sponsor}'
            + (f", started in {start}" if start else ""))
    return {"record": text, "registry_title": title}


def pdb_text(pid: str) -> dict | None:
    e = get_json(client, f"https://data.rcsb.org/rest/v1/core/entry/{pid}")
    if not e or not (e.get("struct") or {}).get("title"):
        return None
    method = ((e.get("exptl") or [{}])[0].get("method") or "").lower()
    year = ((e.get("rcsb_accession_info") or {}).get("initial_release_date") or "")[:4]
    orgs = []
    for ent in ((e.get("rcsb_entry_container_identifiers") or {}).get("polymer_entity_ids") or [])[:3]:
        pe = get_json(client, f"https://data.rcsb.org/rest/v1/core/polymer_entity/{pid}/{ent}") or {}
        orgs += [o.get("scientific_name") for o in pe.get("rcsb_entity_source_organism") or [] if o.get("scientific_name")]
    orgs = list(dict.fromkeys(orgs))[:2]
    title = e["struct"]["title"]
    text = (f'the Protein Data Bank entry "{title}"' + f" ({', '.join(x for x in (method, ' and '.join(orgs), f'released {year}' if year else '') if x)})")
    return {"record": text, "registry_title": title}


QUESTION = ("Find all papers in the collection dated between {start} and {end} that cite {record}. A paper counts if its "
            "text cites this {what}'s identifier, whether it reports the {what} or only refers to it.")


def main():
    con = connect()
    rows = []
    for kind, n, what in (("clinicaltrials", N_TRIAL, "trial"), ("pdb", N_PDB, "PDB entry")):
        cands = candidates(con, kind, n)
        fetch = (lambda c: trial_text(get_json(client, f"https://clinicaltrials.gov/api/v2/studies/{c['target']}"))) \
            if kind == "clinicaltrials" else (lambda c: pdb_text(c["target"]))
        with ThreadPoolExecutor(4) as pool:
            meta = list(pool.map(fetch, cands))
        kept = {"2": [], "3-4": [], "5-10": []}
        want = {"2": int(n * 0.4), "3-4": int(n * 0.35), "5-10": n - int(n * 0.4) - int(n * 0.35)}
        for c, m in zip(cands, meta):
            if m and len(kept[c["size_bin"]]) < want[c["size_bin"]]:
                kept[c["size_bin"]].append((c, m))
        for c, m in [x for b in kept.values() for x in b]:
            # how many answers mention the identifier in title or abstract (what keyword search can see)
            in_abs = con.sql("select count(*) from papers where list_contains($1, id) and (contains(upper(abstract), $2) or contains(upper(title), $2))",
                             params=[c["gold"], c["target"].upper()]).fetchall()[0][0]
            rows.append({"id": f"{'trial' if kind == 'clinicaltrials' else 'pdb'}-{c['target']}", "family": "registry",
                         "kind": kind, "record_id": c["target"],
                         "question": QUESTION.format(start="1 January 2026", end="31 May 2026", record=m["record"], what=what),
                         "gold": c["gold"], "n_gold": len(c["gold"]), "n_all_dates": c["n_all"], "gold_in_abstract": in_abs,
                         "registry_title": m["registry_title"], "window": list(WINDOW)})
        print(f"{kind}: kept {sum(len(b) for b in kept.values())} of {len(cands)} candidates "
              f"({sum(m is None for m in meta)} without usable registry metadata)", flush=True)
    write_jsonl(f"{OUT}/registry.jsonl", rows)
    n_abs = sum(r["gold_in_abstract"] for r in rows)
    n_gold = sum(r["n_gold"] for r in rows)
    print(f"wrote {len(rows)} questions, {n_gold} answers; {n_abs} ({n_abs / n_gold:.0%}) mention the identifier in title or abstract")


if __name__ == "__main__":
    main()
