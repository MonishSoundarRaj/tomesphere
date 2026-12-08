"""Check data/m3 before deploy_dense.sh: every paper id has a unit vector, and no vector is
missing (all zeros) or broken (NaN).

    .venv/bin/python check_vectors.py data/m3
"""
import sys

import numpy as np

out = sys.argv[1]
vec = np.load(f"{out}/vectors.npy", mmap_mode="r")
ids = open(f"{out}/ids.txt").read().split("\n")[: len(vec)]
has_id = np.array([bool(x) for x in ids])
norms = np.empty(len(vec), dtype=np.float32)
for s in range(0, len(vec), 200_000):
    norms[s:s + 200_000] = np.linalg.norm(vec[s:s + 200_000].astype(np.float32), axis=1)
print(f"{len(vec):,} rows, {has_id.sum():,} with an id")
print(f"ids without a vector: {int((has_id & (norms < 0.5)).sum()):,}")
print(f"NaN vectors: {int(np.isnan(norms).sum()):,}")
ok = norms[has_id & (norms >= 0.5)]
print(f"norms of the rest: min {ok.min():.3f} max {ok.max():.3f}")
