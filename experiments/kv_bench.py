"""Benchmark the persistent KV store across index backends.

Run: python -m experiments.kv_bench
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np

from experiments.d4_store import clustered
from mycelium.store import MyceliumKV

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"


def _elapsed(function):
    start = time.perf_counter()
    result = function()
    return result, time.perf_counter() - start


def run():
    rng = np.random.default_rng(7)
    data = clustered(rng, 10000, 64, 100, 0.25, 2.0)
    queries = clustered(rng, 200, 64, 100, 0.25, 2.0)
    keys = [f"doc-{index:05d}" for index in range(len(data))]
    payloads = [{"cluster": int(index % 100)} for index in range(len(data))]

    truth = []
    for query in queries:
        distances = np.sum((data - query) ** 2, axis=1)
        truth.append({keys[index] for index in np.argsort(distances)[:10]})

    configs = [
        ("flat", {}),
        ("d4pq", {"candidates": 300}),
        ("e8pq", {"candidates": 300}),
        ("ivf", {"nlist": 128, "nprobe": 8, "candidates": 300}),
        ("e8ivf", {"nlist": 128, "nprobe": 8, "candidates": 300}),
    ]

    results = {}
    with tempfile.TemporaryDirectory() as temporary:
        for name, kwargs in configs:
            store = MyceliumKV(64, index=name, auto_flush=False, **kwargs)
            _, build_seconds = _elapsed(
                lambda: store.put_many(keys, data, payloads)
            )

            first = queries[0]
            _, index_seconds = _elapsed(lambda: store.nearest(first, k=10))

            hits = 0
            start = time.perf_counter()
            for query, expected in zip(queries, truth):
                found = {match.key for match in store.nearest(query, k=10)}
                hits += len(found & expected)
            nearest_seconds = time.perf_counter() - start
            recall = hits / (len(queries) * 10)

            _, get_seconds = _elapsed(
                lambda: [store.get(key) for key in keys[:1000]]
            )

            store.build_index()
            path = Path(temporary) / f"{name}.npz"
            _, save_seconds = _elapsed(lambda: store.save(path))
            loaded, load_seconds = _elapsed(lambda: MyceliumKV.load(path))
            _, reload_seconds = _elapsed(lambda: loaded.nearest(first, k=10))

            results[name] = {
                "build_ms": round(build_seconds * 1000.0, 1),
                "index_ms": round(index_seconds * 1000.0, 1),
                "get_us": round(get_seconds / 1000.0 * 1e6, 2),
                "nearest_ms": round(nearest_seconds / len(queries) * 1000.0, 3),
                "recall_10": round(recall, 4),
                "save_ms": round(save_seconds * 1000.0, 1),
                "load_ms": round(load_seconds * 1000.0, 1),
                "reload_query_ms": round(reload_seconds * 1000.0, 1),
                "snapshot_bytes": path.stat().st_size,
                "snapshot_mb": round(path.stat().st_size / (1024 * 1024), 2),
            }

    return {
        "dataset": {"n": len(data), "queries": len(queries), "dim": 64, "seed": 7},
        "indexes": results,
    }


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "kv_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
