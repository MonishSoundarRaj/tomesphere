# Building the release and using it offline

TomeBench and the paper's results are described in the top-level README. This folder holds the offline tools;
the scripts below built the release files. Paths are relative to `paper/`, and Python scripts run with
`sigir2027/bench/.venv/bin/python`.

| Part | Scripts |
|---|---|
| Corpus (`papers`) | `release/assemble.py` |
| Link layers (`entities_llm`, `entities_pubtator`, `links`) | `release/bio_tables.py`, `release/pubtator_table.py`, `release/fix_genes.py`, `release/text_links.py`, `release/assemble.py` |
| Citation edges | `release/arxiv_citation_tables.py`, `release/fetch_arxiv.py`, `release/build_citations.py` (then `package.py`, `fix_release.py`) |
| arXiv code, models, videos, reviews | `release/neon_arxiv.py`, `release/build_arxiv_links.py` |
| Tokens per access mode | `sigir2027/bench/token_sample.cjs`, `token_cost.py` |
| Publisher access study | `sigir2027/bench/pubstudy/sample.cjs`, `fetch.py` |
| Quality audit | `sigir2027/bench/audit_sample.py`, `audit_sample_arxiv.py`, `audit_judge.py`, `audit_score.py`, `audit_regene.py` |

## Using the release offline

The dataset is at https://huggingface.co/datasets/MonishSoundarRaj1/tomesphere-v2026.08; `release/kit/` is also copied there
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
