"""Stage the release for Kaggle (written 2026-12-13): kaggle_stage/ with dataset-metadata.json and links to dist/.

Kaggle's CLI archives every subfolder into a temp file before upload (fulltext/ alone is 73 GB), so files go up
flat as <table>-<file>, e.g. fulltext/data_12.parquet -> fulltext-data_12.parquet. The description is the HF card
with a note on the naming and a Kaggle "Use" section.

    ~/miniconda3/bin/python3 -I publish/kaggle_stage.py          # from paper/release
    kaggle datasets create -p kaggle_stage --public --keep-tabular -r skip
"""
import json
import os
import re

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST, STAGE = os.path.join(HERE, "dist"), os.path.join(HERE, "kaggle_stage")
HF = "https://huggingface.co/datasets/MonishSoundarRaj1/tomesphere-v2026.08"
SLUG = "monishsoundarraj/tomesphere-v2026-08"

NOTE = f"""This is a mirror of the [Hugging Face release]({HF}), with the same files. Kaggle keeps files in one folder,
so each file name starts with its table and a dash: `papers-data_0.parquet`, `fulltext-data_12.parquet`,
`vectors_bge_m3-part-00003.parquet`, `sample-papers.parquet`, `kit-tomesphere_mcp.py`. The part before the first `-`
is the table name used below. `SHA256SUMS` lists the Hugging Face paths (`fulltext/data_12.parquet`)."""

USE = """## Use

```python
import duckdb
D = "/kaggle/input/tomesphere-v2026-08"   # or your download folder
duckdb.sql(f\"\"\"
  select p.title, s.tldr
  from '{D}/papers-*.parquet' p join '{D}/summaries-*.parquet' s using (id)
  where p.source = 'arxiv' and list_contains(p.categories, 'cs.IR') limit 10
\"\"\").df()
```

The MCP kit (`kit-tomesphere_mcp.py`) and the [ir_datasets](https://ir-datasets.com) loader (`kit-tomesphere_ir.py`)
expect one folder per table. This rebuilds that layout with links, without copying anything:

```python
import glob, os
src, dst = "/kaggle/input/tomesphere-v2026-08", "tomesphere"
for f in glob.glob(f"{src}/*-*"):
    table, name = os.path.basename(f).split("-", 1)
    if table != "LICENSE":
        os.makedirs(f"{dst}/{table}", exist_ok=True)
        os.symlink(f, f"{dst}/{table}/{name}")
```

Then follow *With an agent (MCP)* on the [Hugging Face card](""" + HF + """). Hosted, nothing to download: add
`https://mcp.tomesphere.com/api/mcp` to any MCP client. The code that builds the release and reproduces the paper's
tables is at https://github.com/MonishSoundarRaj/tomesphere.

"""


def description():
    card = open(os.path.join(DIST, "README.md")).read()
    body = card.split("\n---\n", 1)[1].lstrip()  # drop the YAML header
    body = re.sub(r"\A# [^\n]*\n+", "", body)  # Kaggle shows the title itself
    first, rest = body.split("\n\n", 1)
    body = f"{first}\n\n{NOTE}\n\n{rest}"
    start, end = body.index("## Use\n"), body.index("## Citation\n")
    body = body[:start] + USE + body[end:]
    old = "- **Distribution.** Hugging Face (DOI"
    assert body.count(old) == 1
    return body.replace(old, "- **Distribution.** Hugging Face and this Kaggle mirror (DOI")


def main():
    os.makedirs(STAGE, exist_ok=True)
    n = size = 0
    for entry in sorted(os.listdir(DIST)):
        src = os.path.join(DIST, entry)
        files = ([(f"{entry}-{f}", os.path.join(src, f)) for f in sorted(os.listdir(src))] if os.path.isdir(src)
                 else [(entry, src)])
        for name, path in files:
            link = os.path.join(STAGE, name)
            if not os.path.lexists(link):
                os.symlink(path, link)
            n, size = n + 1, size + os.path.getsize(path)
    meta = {"title": "Tomesphere: 8.6M Papers with Full Text",
            "subtitle": "arXiv and biomedical papers with full text, citations, entities and vectors",
            "id": SLUG, "licenses": [{"name": "ODC-BY-1.0"}],
            "keywords": ["biology", "computer science", "nlp", "medicine", "text"],
            "description": description()}
    assert 6 <= len(meta["title"]) <= 50 and 20 <= len(meta["subtitle"]) <= 80
    json.dump(meta, open(os.path.join(STAGE, "dataset-metadata.json"), "w"), indent=1)
    print(f"{n} files, {size / 1e9:.1f} GB in {STAGE}")


if __name__ == "__main__":
    main()
