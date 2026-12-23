# Tomesphere and TomeBench

[![Hugging Face dataset](https://img.shields.io/badge/%F0%9F%A4%97%20dataset-tomesphere--v2026.08-ffcc4d)](https://huggingface.co/datasets/MonishSoundarRaj1/tomesphere-v2026.08)
[![Paper DOI](https://img.shields.io/badge/paper%20DOI-10.83249%2Fx74z--h983-blue)](https://doi.org/10.83249/x74z-h983)
[![Data DOI](https://img.shields.io/badge/data%20DOI-10.57967%2Fhf%2F12421-blue)](https://doi.org/10.57967/hf/12421)
[![Kaggle mirror](https://img.shields.io/badge/Kaggle-mirror-20BEFF?logo=kaggle&logoColor=white)](https://www.kaggle.com/datasets/monishsoundarraj/tomesphere-v2026-08)
[![MCP server](https://img.shields.io/badge/MCP-mcp.tomesphere.com-6f42c1)](https://mcp.tomesphere.com/api/mcp)
[![Code: Apache 2.0](https://img.shields.io/badge/code-Apache%202.0-blue.svg)](LICENSE)
[![Data: ODC-By 1.0](https://img.shields.io/badge/data-ODC--By%201.0-2ea44f.svg)](https://opendatacommons.org/licenses/by/1-0/)

Code for **Tomesphere**, a fixed snapshot of 8,589,554 arXiv and biomedical papers (full text for 5.7M, 64.5M
citations, links to clinical trials, PDB entries and other records), served to language-model agents as Model
Context Protocol (MCP) tools, and for **TomeBench**, 778 questions about papers from January to May 2026 that test
what those tools let an agent find.

| | |
|---|---|
| Paper (preprint, 20 pages) | [Tomesphere and TomeBench: Measuring What Literature Agents Need from Their Tools](https://www.alphaxiv.org/abs/2612.tomesphere-tomebench-literature-agent-tools) on alphaXiv, DOI [10.83249/x74z-h983](https://doi.org/10.83249/x74z-h983); also on [tomesphere.com](https://tomesphere.com/research/tomebench) ([PDF](https://tomesphere.com/research/tomesphere-tomebench.pdf)) |
| Data (Parquet, 140 GB, and a 10,000-paper sample) | [Hugging Face](https://huggingface.co/datasets/MonishSoundarRaj1/tomesphere-v2026.08), DOI [10.57967/hf/12421](https://doi.org/10.57967/hf/12421) |
| Same files on Kaggle | [Kaggle mirror](https://www.kaggle.com/datasets/monishsoundarraj/tomesphere-v2026-08), with a [quickstart notebook](https://www.kaggle.com/code/monishsoundarraj/tomesphere-quickstart) |
| TomeBench questions | [Hugging Face](https://huggingface.co/datasets/MonishSoundarRaj1/tomebench) |
| Try it in the browser | [Tomesphere Search](https://huggingface.co/spaces/MonishSoundarRaj1/tomesphere-search) |
| Hosted MCP endpoint (free, no account) | `https://mcp.tomesphere.com/api/mcp` |
| Website | [tomesphere.com](https://tomesphere.com) |

## Use the tools

**Hosted.** Add the endpoint to any MCP client, for example Claude Code:

```bash
claude mcp add --transport http tomesphere https://mcp.tomesphere.com/api/mcp
```

**Offline, from the files.** `paper/release/kit/tomesphere_mcp.py` answers eight of the nine tools from a local copy
of the dataset, with no network access (search is BM25):

```bash
pip install "mcp>=1.2" duckdb numpy pyarrow tantivy
python paper/release/kit/tomesphere_mcp.py build DATA      # once; DATA is the dataset folder or its sample/
claude mcp add tomesphere-offline -- python /abs/path/tomesphere_mcp.py serve /abs/path/DATA
```

## TomeBench

Questions and gold sets are in `paper/eval/bench/data/tomebench/`:

| File | Questions |
|---|---|
| `registry.jsonl`, `registry_gold_v3.json` | 278 scored: find every 2026 paper citing a trial or PDB entry described without its identifier |
| `cite.jsonl`, `cite_bio_ids.txt` | 200: find every 2026 paper citing two given papers (100 biomedical, 100 arXiv) |
| `read.jsonl` | 300 multiple-choice questions about one paper's results |
| `window_ids.tsv` | maps any identifier of a window paper to its snapshot id, for scoring |

The harness runs on [Inspect](https://inspect.aisi.org.uk/). Tasks and the agent are in
`paper/eval/bench/tomebench/` (`tasks.py`, `agent.py`); the tool servers are `offline_toolserver.py` (our
tools over the files) and `open_toolserver.py` (Europe PMC and OpenAlex). For example:

```bash
cd paper/eval/bench
inspect eval tomebench/tasks.py@registry --solver tomebench/agent.py@find_all -S backend=offline_fta --model <provider/model>
python tomebench/report.py          # scores, paired tests
```

## Reproduce the paper

| Result | Script | Output |
|---|---|---|
| Benchmark table | `tomebench/paper_table.py` | `tables/tomebench.tex` |
| Figures | `tomebench/paper_figures.py` | `figures/` |
| Significance, intervals, Holm | `tomebench/rq1_stats.py` | `logs/diag/rq1_stats.txt` |
| What each tool set can reach | `tomebench/epmc_ceiling.py`, `tomebench/reach_controlled.py` | `logs/diag/` |
| Gold check against Europe PMC's data | `tomebench/adjudicate.py` | `logs/diag/adjudicate.txt` |
| Model and tool-set variance | `tomebench/rq1_decomp.py` | `logs/diag/rq1_decomp.txt` |
| Tool-output cap and paging | `tomebench/read_offset_check.py` | `logs/diag/read_offset_check.txt` |
| Search without an agent | `tomebench/retrieval_eval.py` | `tables/retrieval.tex` |
| Building the snapshot | `paper/release/*.py` | the dataset |

Paths in the second column are relative to `paper/eval/bench/`.

## License

Code: Apache 2.0. Our data layers: ODC-By 1.0; each paper's text keeps its own license, listed per row in the dataset.

## Citation

The paper:

```bibtex
@misc{soundarraj2026tomebench,
  title        = {Tomesphere and TomeBench: Measuring What Literature Agents Need from Their Tools},
  author       = {Soundar Raj, Monish},
  year         = {2026},
  month        = dec,
  publisher    = {alphaXiv},
  doi          = {10.83249/x74z-h983},
  url          = {https://www.alphaxiv.org/abs/2612.tomesphere-tomebench-literature-agent-tools},
  note         = {Preprint}
}
```

The dataset:

```bibtex
@misc{soundarraj2026tomesphere,
  title        = {Tomesphere: Open Tools over 8.6M Papers and 5.7M Full Texts for Literature Agents},
  author       = {Soundar Raj, Monish},
  year         = {2026},
  doi          = {10.57967/hf/12421},
  howpublished = {\url{https://huggingface.co/datasets/MonishSoundarRaj1/tomesphere-v2026.08}}
}
```
