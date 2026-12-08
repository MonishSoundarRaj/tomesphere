# Reproducing the paper

Every number in the SIGIR 2027 paper comes from a script in this repository and a log kept next to it.
Paths are relative to `paper/`. Python scripts run with `sigir2027/bench/.venv/bin/python`.

| Paper | Script | Output |
|---|---|---|
| Fig. 2, corpus by source | `release/assemble.py` | `release/logs/assemble.txt` |
| Table 2, link layers | `release/bio_tables.py`, `release/pubtator_table.py`, `release/fix_genes.py`, `release/assemble.py` | `release/logs/` |
| Citation edges | `release/arxiv_citation_tables.py`, `release/fetch_arxiv.py`, `release/build_citations.py` (then `package.py`, `fix_release.py`) | `release/logs/build_citations.txt` |
| arXiv code, models, videos, reviews | `release/neon_arxiv.py` (`links`), `release/build_arxiv_links.py` | `release/logs/build_arxiv_links.txt` |
| Table 4, tokens per access mode | `sigir2027/bench/token_sample.cjs`, `token_cost.py` | `sigir2027/bench/logs/console/` |
| Publisher access study | `sigir2027/bench/pubstudy/sample.cjs`, `fetch.py` | `pubstudy/table200.txt`, `table200_biorxiv_10s.txt` |
| Table 5 and agent results | `sigir2027/bench/tome_agent.py`, `run_eval.sh`, `final_runs.sh`, `scores.py` | `sigir2027/bench/RESULTS.md`, `logs/` (Inspect logs) |
| arXiv API baseline | `sigir2027/bench/open_toolserver.py` (port 7903) | `sigir2027/bench/logs/` |
| Without arXiv full text | `sigir2027/bench/noarxivft_runs.sh`, `paired_noarxivft.py` | `logs/console/` |
| Quality audit | `sigir2027/bench/audit_sample.py`, `audit_sample_arxiv.py`, `audit_judge.py`, `audit_score.py`, `audit_regene.py` | `sigir2027/bench/logs/audit/AUDIT_RESULTS.md` |

The agent runs need an OpenAI-compatible endpoint for the four models (we used Cloudflare Workers AI through
`cf_proxy.py`) and the hosted MCP endpoint `https://mcp.tomesphere.com/api/mcp`, which the paper's runs used.
Inspect logs of every run open with `inspect view --log-dir sigir2027/bench/logs`.

## Using the release offline

The dataset is at https://huggingface.co/datasets/Leonickson/tomesphere-v2026.08; `release/kit/` is also copied there
as `kit/`.

**MCP server.** `kit/tomesphere_mcp.py` serves eight of the hosted server's nine tools from a local copy of the files,
with no network access (search is BM25 only, so rankings differ from the hosted search; `get_structure` is left out):

```bash
pip install "mcp>=1.2" duckdb numpy pyarrow tantivy
python tomesphere_mcp.py build DATA      # once: BM25 index and SPECTER2 matrix in DATA/_offline (~20 GB for the full release)
claude mcp add tomesphere-offline -- python /abs/path/tomesphere_mcp.py serve /abs/path/DATA
```

`DATA` is the downloaded dataset folder or its `sample/` folder.

**ir_datasets.**

```python
import tomesphere_ir, ir_datasets          # kit/tomesphere_ir.py
ds = ir_datasets.load("tomesphere/v2026.08/arxiv")
print(ds.docs_count(), next(ds.docs_iter()).text[:200])
```

Set `TOMESPHERE_DATA` to a local copy of the files to avoid reading from the Hub.
