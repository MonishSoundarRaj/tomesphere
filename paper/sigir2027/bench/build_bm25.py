"""Build a BM25 index over title + abstract + summary for every paper in the snapshot, the
abstract-level keyword search that Tomesphere's Meilisearch index (titles, authors, summaries)
lacks. Built locally with tantivy from two free sources, then copied to the server.

    .venv/bin/python build_bm25.py data/abstracts/papers_load.dump data/abstracts/arxiv.csv.gz data/bm25

papers_load.dump: the R2 backup of the biomedical papers (pg_dump -Fc; read with pg_restore).
arxiv.csv.gz: id, title, abstract, tldr, date of the arXiv papers, from the live database.
"""
import csv
import gzip
import io
import os
import re
import subprocess
import sys
import time

import tantivy

from pubdate import published

PG_RESTORE = "/opt/homebrew/opt/postgresql@17/bin/pg_restore"
csv.field_size_limit(1 << 30)


def schema() -> tantivy.Schema:
    b = tantivy.SchemaBuilder()
    b.add_text_field("id", stored=True, tokenizer_name="raw")
    b.add_text_field("date", stored=True, tokenizer_name="raw")
    b.add_unsigned_field("day", fast=True, indexed=True)  # YYYYMMDD, for date filters
    for f in ("title", "abstract", "tldr"):
        b.add_text_field(f, stored=False, tokenizer_name="en_stem", index_option="position")
    return b.build()


def unescape_copy(v: str) -> str | None:
    """COPY text format: \\N is null; backslash escapes \\t \\n \\r \\\\."""
    if v == r"\N":
        return None
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(m[1], m[1]), v)


def bio_rows(dump: str):
    p = subprocess.Popen([PG_RESTORE, "--data-only", "-f", "-", dump], stdout=subprocess.PIPE)
    cols = None
    for raw in io.TextIOWrapper(p.stdout, encoding="utf-8", errors="replace"):
        if cols is None:
            if m := re.match(r"COPY \S+ \((.+)\) FROM stdin;", raw):
                cols = [c.strip().strip('"') for c in m[1].split(",")]
                ix = {c: cols.index(c) for c in ("id", "title", "abstract", "tldr", "date")}
            continue
        if raw.startswith("\\."):
            break
        f = raw.rstrip("\n").split("\t")
        yield {c: unescape_copy(f[i]) for c, i in ix.items()}
    p.wait()


def arxiv_rows(path: str):
    with gzip.open(path, "rt", encoding="utf-8", newline="") as fh:
        for pid, title, abstract, tldr, d in csv.reader(fh):
            yield {"id": pid, "title": title, "abstract": abstract, "tldr": tldr, "date": d}


def main(dump: str, arxiv: str, out: str):
    os.makedirs(out, exist_ok=True)
    index = tantivy.Index(schema(), path=out)
    w = index.writer(heap_size=2_000_000_000, num_threads=8)
    n, t0 = 0, time.time()
    for rows in (bio_rows(dump), arxiv_rows(arxiv) if arxiv != "-" else []):  # "-": biomedical only
        for r in rows:
            if not r["id"]:
                continue
            d = published(r["id"], r["date"])  # the date the live search filters on
            doc = tantivy.Document(id=r["id"], date=d, title=r["title"] or "", abstract=r["abstract"] or "",
                                   tldr=r["tldr"] or "")
            if re.match(r"^\d{4}-\d{2}-\d{2}$", d):
                doc.add_unsigned("day", int(d.replace("-", "")))
            w.add_document(doc)
            n += 1
            if n % 500_000 == 0:
                print(f"{n:,} papers, {time.time() - t0:.0f}s", flush=True)
    w.commit()
    w.wait_merging_threads()
    print(f"done: {n:,} papers in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
