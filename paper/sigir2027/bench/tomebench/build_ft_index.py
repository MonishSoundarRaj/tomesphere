"""BM25 index over the full text (title, abstract, body, tables, figure legends) of the snapshot papers dated in the
benchmark window, for the full-text search condition (TOME_EXTRA=fulltext in offline_toolserver.py). The agent harness
always limits search_papers to the window, so a window-only index returns the same hits as one over the whole
snapshot would for these questions.

    .venv/bin/python -u tomebench/build_ft_index.py | tee logs/console/build_ft_index.txt
Writes data/tomebench/bm25_fulltext_window/ (tantivy; ids and dates stored, text not stored).
With the argument `all`, indexes every full text in the snapshot (5.8M papers, 260 GB of text) into
release/offline_index/bm25_fulltext/ and stops if the disk falls under 25 GB free.
"""
import glob
import os
import shutil
import sys
import time

import tantivy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import DIST, OUT, connect  # noqa: E402

ALL = sys.argv[1:] == ["all"]
PATH = os.path.abspath(f"{DIST}/../offline_index/bm25_fulltext") if ALL else f"{OUT}/bm25_fulltext_window"
MIN_FREE = 25e9


def schema() -> tantivy.Schema:
    b = tantivy.SchemaBuilder()
    b.add_text_field("id", stored=True, tokenizer_name="raw")
    b.add_text_field("date", stored=True, tokenizer_name="raw")
    b.add_text_field("body", stored=False, tokenizer_name="en_stem", index_option="position")
    return b.build()


def main():
    con = connect(threads=6)
    con.sql("set memory_limit = '12GB'")
    con.sql("set max_temp_directory_size = '20GiB'")
    shutil.rmtree(PATH, ignore_errors=True)
    os.makedirs(PATH)
    w = tantivy.Index(schema(), path=PATH).writer(heap_size=2_000_000_000, num_threads=4)
    n, t0 = 0, time.time()
    files = sorted(glob.glob(f"{DIST}/fulltext/*.parquet")) + sorted(glob.glob(f"{DIST}/fulltext_arxiv/*.parquet"))
    for i, f in enumerate(files, 1):  # one file per query, so DuckDB never holds more than one file's text
        res = con.sql(f"""select f.id, p.date, concat_ws(' ', f.title, f.abstract, f.body_md, f.tables::varchar, f.figures::varchar)
                          from read_parquet('{f}') f join {"papers" if ALL else "win"} p using (id)""")
        reader = res.to_arrow_reader(2_000) if hasattr(res, "to_arrow_reader") else res.fetch_arrow_reader(2_000)
        for batch in reader:
            for pid, date, text in zip(*(batch.column(i).to_pylist() for i in range(3))):
                w.add_document(tantivy.Document(id=pid, date=date or "", body=text or ""))
            n += batch.num_rows
        del reader, res
        if i % 20 == 0:
            w.commit()  # keep what is done if a later file fails
        free = shutil.disk_usage(PATH).free
        print(f"{i}/{len(files)} files, {n:,} papers, {time.time() - t0:.0f}s, {free / 1e9:.0f} GB free", flush=True)
        if free < MIN_FREE:
            sys.exit(f"stopped: under {MIN_FREE / 1e9:.0f} GB free (partial index left in {PATH})")
    w.commit()
    w.wait_merging_threads()
    print(f"done: {n:,} papers, {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
