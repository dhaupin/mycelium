"""Compare code-only compact snapshots with exact-vector snapshots.

Run: python -m experiments.compact_snapshot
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

CONFIGS = [
    ("exact_flat", {"index": "flat"}),
    ("exact_e8pq", {"index": "e8pq"}),
    ("compact_flat_6_5", {"index": "flat", "compact": True, "residual_bits": 5}),
    ("compact_e8pq_6_5", {"index": "e8pq", "compact": True, "residual_bits": 5}),
    ("compact_flat_6_4", {"index": "flat", "compact": True, "residual_bits": 4}),
]


def run():
    rng = np.random.default_rng(7)
    n = 10_000
    dim = 64
    queries = 200
    data = clustered(rng, n, dim, 100, 0.25, 2.0)
    query_data = clustered(rng, queries, dim, 100, 0.25, 2.0)
    keys = [f"k{i}" for i in range(n)]
    truth = [
        {keys[i] for i in np.argsort(np.sum((data - query) ** 2, axis=1))[:10]}
        for query in query_data
    ]

    report = {"n": n, "dim": dim, "queries": queries, "modes": {}}
    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)
        for name, options in CONFIGS:
            path = temporary / f"{name}.npz"
            store = MyceliumKV(
                64, auto_flush=False, fsync=False, **options
            )
            store.put_many(keys, data)
            start = time.perf_counter()
            if not options.get("compact"):
                store.build_index()
            build_ms = (time.perf_counter() - start) * 1000.0
            start = time.perf_counter()
            store.save(path)
            save_ms = (time.perf_counter() - start) * 1000.0
            size = path.stat().st_size

            start = time.perf_counter()
            loaded = MyceliumKV.load(path, fsync=False)
            load_ms = (time.perf_counter() - start) * 1000.0

            start = time.perf_counter()
            loaded.nearest(query_data[0], k=10)
            first_query_ms = (time.perf_counter() - start) * 1000.0

            start = time.perf_counter()
            hits = 0
            for query, expected in zip(query_data, truth):
                hits += len(
                    {match.key for match in loaded.nearest(query, k=10)}
                    & expected
                )
            query_ms = (time.perf_counter() - start) * 1000.0

            mse = (
                float(
                    np.mean(
                        np.sum(
                            (np.asarray(loaded._vectors) - data) ** 2, axis=1
                        )
                    )
                )
                if options.get("compact")
                else 0.0
            )
            report["modes"][name] = {
                "compact": bool(options.get("compact")),
                "index": options["index"],
                "residual_bits": options.get("residual_bits"),
                "snapshot_mb": round(size / 1e6, 3),
                "bytes_per_vector": round(size / n, 1),
                "mse": round(mse, 6),
                "recall_10": round(hits / (queries * 10), 4),
                "build_ms": round(build_ms, 1),
                "save_ms": round(save_ms, 1),
                "load_ms": round(load_ms, 1),
                "first_query_ms": round(first_query_ms, 1),
                "query_ms": round(query_ms, 1),
            }
            print(name, report["modes"][name])
    return report


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "compact_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
