"""Paper vectors as Parquet shards of 500,000 rows: id, vector (fixed-size list of float16).

    ../sigir2027/bench/.venv/bin/python pack_vectors.py ../sigir2027/bench/data/m3/vectors.npy ../sigir2027/bench/data/m3/ids.txt dist/vectors_bge_m3
    ../sigir2027/bench/.venv/bin/python pack_vectors.py raw/specter2/all_emb_f16.npy raw/specter2/all_ids.txt dist/vectors_specter2
"""
import os
import sys

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

SHARD = 500_000

vec_path, ids_path, out = sys.argv[1:4]
vecs = np.load(vec_path, mmap_mode="r")
ids = open(ids_path).read().split("\n")[: len(vecs)]
assert len(ids) == len(vecs) and ids[-1], (len(ids), len(vecs))
os.makedirs(out, exist_ok=True)
dim = vecs.shape[1]
for k, start in enumerate(range(0, len(ids), SHARD)):
    v = np.ascontiguousarray(vecs[start:start + SHARD], dtype=np.float16)
    col = pa.FixedSizeListArray.from_arrays(pa.array(v.reshape(-1), type=pa.float16()), dim)
    t = pa.table({"id": pa.array(ids[start:start + SHARD]), "vector": col})
    pq.write_table(t, f"{out}/part-{k:05d}.parquet", compression="zstd", row_group_size=50_000)
    print(f"{out}/part-{k:05d}.parquet {len(t):,}", flush=True)
