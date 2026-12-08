# Tomesphere snapshot v2026.08: release build (private until the user says "post")

Nothing here is published. Inputs are free public sources plus our own R2 backups; no paid compute.

## Inputs (raw/)

| File | From | What |
|---|---|---|
| bio_papers_load.parquet | R2 `tomesphere-db-backups/2026-09-01/papers_load.dump` via `dump_to_parquet.py` | all 5,538,742 biomedical papers, every column as text |
| arxiv_papers.parquet | `arxiv_table.py`: our 3,050,812 ids + arXiv metadata snapshot (CC0, HF mirror 2026-10-27) | authors, DOI, categories, license, first and latest version dates |
| pmc/licenses.jsonl | `pmc_licenses.py`: NLM PMC Article Datasets (anonymous HTTPS) | license_code, PMID, manuscript and retraction flags per PMCID |
| pmc/removed_phe_articles_oa_subset.csv | NLM | 40,864 articles withdrawn from OA (8 are in the snapshot) |
| rxiv/licenses.jsonl | `rxiv_licenses.py`: api.biorxiv.org | license and journal DOI per preprint version |
| pubtator3/*2pubtator3.gz | NCBI FTP, 2026-11-17 (public domain) | curated entity links by PMID |
| citation_edges2.dump, works_meta.dump | R2 backups | 122M OpenAlex citation edges, cited-work metadata |
| ncbi_gene/gene_info.gz | NCBI FTP | genes of all organisms, for the gene-link fix |
| ../sigir2027/bench/data/m3/ | local | bge-m3 vectors (1024-d fp16) for all 8,589,554 papers |

## Tables (out/)

| Table | Rows | Status |
|---|---|---|
| papers | 8.59M | to build: metadata, license, abstract where allowed |
| summaries | 5,035,193 | built (`bio_tables.py`) |
| entities_llm | 11.6M links, 3,431,896 papers | built; gene/protein links pending the fix decision |
| entities_pubtator | | `pubtator_table.py`, after the PMC license fetch |
| links | 991,999 (NCT, PDB, COD, Zenodo) | built; corrected table (`build_links_v3.py`) swapped in 2026-11-26, released one in `out/links_v1_released/` |
| citations | | to build from citation_edges2; arXiv side needs the Neon OpenAlex ids |
| vectors | 8.59M | to package |
| fulltext, fulltext_nc | | to fetch from R2 for open / restricted licenses only (`licenses.py`) |

Counts match Table 2 of the paper (NCT 171,352; PDB 103,543; COD 29,891; Zenodo 12,002; abstract entities 3,431,896).

## Quality audit

`../sigir2027/bench/audit_*.py`, outputs in `../sigir2027/bench/logs/audit/`. 200 random biomedical papers
with a summary, two judges (GLM-5.3, DeepSeek V4.1 Flash) and a 50-paper hand check (`audit_sheet.html`).
