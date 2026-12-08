"""T37: local shard contract benchmark.

Run: python -m experiments.sharded_db
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store.kv import MyceliumKV
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/shard_report.json"


def build_dataset(n=512, dim=64, clusters=12, seed=37):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim))
    labels = rng.integers(0, clusters, size=n)
    vectors = centers[labels] + 0.3 * rng.normal(size=(n, dim))
    return [f"doc-{number:04d}" for number in range(n)], vectors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shards", type=int, default=4)
    args = parser.parse_args()
    keys, vectors = build_dataset()
    with tempfile.TemporaryDirectory() as directory:
        start = time.perf_counter()
        db = ShardedDB(directory, dim=vectors.shape[1], shards=args.shards)
        db.put_many(keys, vectors)
        put_ms = (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        db.flush()
        flush_ms = (time.perf_counter() - start) * 1000

        start = time.perf_counter()
        loaded = ShardedDB(directory, dim=vectors.shape[1])
        reload_ms = (time.perf_counter() - start) * 1000
        distribution = loaded.stats()["distribution"]

        flat = MyceliumKV(vectors.shape[1], index="flat")
        flat.put_many(keys, vectors)
        queries = vectors[:24]
        start = time.perf_counter()
        sharded_matches = [loaded.search(query, k=10) for query in queries]
        sharded_ms = (time.perf_counter() - start) * 1000
        start = time.perf_counter()
        flat_matches = [flat.nearest(query, k=10) for query in queries]
        flat_ms = (time.perf_counter() - start) * 1000
        recall = float(
            np.mean(
                [
                    len({match.key for match in sharded} & {match.key for match in exact})
                    / 10
                    for sharded, exact in zip(sharded_matches, flat_matches)
                ]
            )
        )

        deleted = keys[:20]
        for key in deleted:
            loaded.delete(key)
        loaded.flush()
        reloaded = ShardedDB(directory, dim=vectors.shape[1])
        deleted_absent = all(key not in reloaded for key in deleted)
        shard_files = list(Path(directory).glob("shard-*.myc"))
        size_mb = sum(path.stat().st_size for path in shard_files) / (1024 * 1024)
        report = {
            "schema": "mycelium-shard-report@1",
            "shards": args.shards,
            "dim": int(vectors.shape[1]),
            "vectors": len(keys),
            "put_ms": round(put_ms, 2),
            "flush_ms": round(flush_ms, 2),
            "reload_ms": round(reload_ms, 2),
            "distribution": distribution,
            "search_ms": round(sharded_ms, 3),
            "flat_search_ms": round(flat_ms, 3),
            "recall_at_10": round(recall, 4),
            "deleted": len(deleted),
            "deleted_absent": deleted_absent,
            "reloaded_count": len(reloaded),
            "size_mb": round(size_mb, 4),
            "spec_hash": reloaded.spec.spec_hash(),
        }
        REPORT.parent.mkdir(parents=True, exist_ok=True)
        REPORT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
