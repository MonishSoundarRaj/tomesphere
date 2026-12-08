"""Writes dist/SHA256SUMS for every Parquet file in dist/ (also done at the end of package.py).

    ../sigir2027/bench/.venv/bin/python sums.py dist
"""
import glob
import hashlib
import os
import sys

dist = sys.argv[1].rstrip("/")
with open(f"{dist}/SHA256SUMS", "w") as f:
    for p in sorted(glob.glob(f"{dist}/*/*.parquet")):
        h = hashlib.sha256()
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 24), b""):
                h.update(chunk)
        f.write(f"{h.hexdigest()}  {os.path.relpath(p, dist)}\n")
print(len(glob.glob(f"{dist}/*/*.parquet")), "files")
