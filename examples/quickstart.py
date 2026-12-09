"""Minimal installed-package quickstart. No experiments imports."""

from pathlib import Path

import numpy as np

from mycelium import MyceliumDB

work = Path(__file__).resolve().parent / "quickstart-data"
work.mkdir(exist_ok=True)

vectors = np.random.default_rng(7).normal(size=(128, 64))
keys = [f"v{index:03d}" for index in range(len(vectors))]

with MyceliumDB.open(work / "demo.npz", dim=64, compact=True, auto_flush=False) as db:
    db.put_many(keys, vectors, [{"i": index} for index in range(len(vectors))])
    hits = db.search(vectors[0], k=3)
    stats = db.export_portable(work / "demo.mycs")
    print("top:", hits[0].key, "count:", len(db), "snapshot_mb:", stats["file_mb"])
