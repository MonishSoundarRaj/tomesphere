"""Biomedical papers backup (R2 papers_load.dump, pg_dump -Fc, 2026-09-01) -> one Parquet file with
every column as text, exactly as COPY wrote it (arrays and JSON still in Postgres text form).
Later steps parse the columns they need; this only moves the data out of the dump format once.

    ../sigir2027/bench/.venv/bin/python dump_to_parquet.py ../sigir2027/bench/data/abstracts/papers_load.dump raw/bio_papers_load.parquet
"""
import io
import re
import subprocess
import sys

import pyarrow as pa
import pyarrow.parquet as pq

PG_RESTORE = "/opt/homebrew/opt/postgresql@17/bin/pg_restore"
BATCH = 100_000


def unescape_copy(v: str) -> str | None:
    """COPY text format: \\N is null; backslash escapes \\t \\n \\r \\\\."""
    if v == r"\N":
        return None
    return re.sub(r"\\(.)", lambda m: {"t": "\t", "n": "\n", "r": "\r", "\\": "\\"}.get(m[1], m[1]), v)


def main(dump: str, out: str):
    p = subprocess.Popen([PG_RESTORE, "--data-only", "-f", "-", dump], stdout=subprocess.PIPE)
    cols, writer, batch, n, bad = None, None, [], 0, 0
    for raw in io.TextIOWrapper(p.stdout, encoding="utf-8", errors="replace"):
        if cols is None:
            if m := re.match(r"COPY \S+ \((.+)\) FROM stdin;", raw):
                cols = [c.strip().strip('"') for c in m[1].split(",")]
                schema = pa.schema([(c, pa.string()) for c in cols])
                writer = pq.ParquetWriter(out, schema, compression="zstd")
            continue
        if raw.startswith("\\."):
            break
        f = raw.rstrip("\n").split("\t")
        if len(f) != len(cols):
            bad += 1
            continue
        batch.append([unescape_copy(v) for v in f])
        if len(batch) == BATCH:
            writer.write_table(pa.table(list(zip(*batch)), schema=schema))
            n += len(batch)
            batch = []
            print(f"{n:,} rows", flush=True)
    if batch:
        writer.write_table(pa.table(list(zip(*batch)), schema=schema))
        n += len(batch)
    writer.close()
    p.wait()
    print(f"done: {n:,} rows, {bad} malformed lines skipped")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
