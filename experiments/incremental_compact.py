"""Benchmark incremental compact persistence.

Run: python -m experiments.incremental_compact
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

import numpy as np

from experiments.d4_store import clustered
from mycelium.store import MyceliumKV

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"


def _recall(store, queries, truth):
    hits = 0
    for query, expected in zip(queries, truth):
        hits += len({match.key for match in store.nearest(query, k=10)} & expected)
    return hits / (len(queries) * 10)


def run():
    rng = np.random.default_rng(7)
    dim = 64
    n_initial = 9_000
    n_new = 1_000
    n_total = n_initial + n_new
    data = clustered(rng, n_total, dim, 100, 0.25, 2.0)
    queries = clustered(rng, 200, dim, 100, 0.25, 2.0)
    keys = [f"k{i}" for i in range(n_total)]
    truth = [
        {keys[i] for i in np.argsort(np.sum((data - query) ** 2, axis=1))[:10]}
        for query in queries
    ]

    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)
        path = temporary / "incremental.npz"
        store = MyceliumKV(
            64,
            index="flat",
            compact=True,
            path=path,
            auto_flush=False,
            fsync=False,
        )
        store.put_many(keys[:n_initial], data[:n_initial])
        start = time.perf_counter()
        store.save(path)
        initial_save_ms = (time.perf_counter() - start) * 1000.0
        before = [id(code) for code in store._codes]

        start = time.perf_counter()
        store.put_many(keys[n_initial:], data[n_initial:])
        incremental_put_ms = (time.perf_counter() - start) * 1000.0
        reused = all(id(store._codes[i]) == before[i] for i in range(n_initial))
        encoded_on_put = sum(
            code is not None for code in store._codes[n_initial:]
        )
        wal_mb = os.path.getsize(store.log_path) / 1e6
        operations = [
            json.loads(line)["op"]
            for line in store.log_path.read_text().splitlines()
        ]

        missing = sum(code is None for code in store._codes)
        start = time.perf_counter()
        store.flush()
        incremental_flush_ms = (time.perf_counter() - start) * 1000.0
        snapshot_mb = path.stat().st_size / 1e6
        bytes_per_vector = round(path.stat().st_size / n_total, 1)

        loaded = MyceliumKV.load(path, fsync=False)
        incremental_recall = _recall(loaded, queries, truth)

        crash_path = temporary / "crash.npz"
        crash = MyceliumKV(
            64,
            index="flat",
            compact=True,
            path=crash_path,
            auto_flush=False,
            fsync=False,
        )
        crash.put_many(keys[:n_initial], data[:n_initial])
        crash.save(crash_path)
        crash.put_many(keys[n_initial:], data[n_initial:])
        start = time.perf_counter()
        replayed = MyceliumKV.load(crash_path, fsync=False)
        replay_ms = (time.perf_counter() - start) * 1000.0
        replay_recall = _recall(replayed, queries, truth)

        full_path = temporary / "full.npz"
        full = MyceliumKV(
            64,
            index="flat",
            compact=True,
            path=full_path,
            auto_flush=False,
            fsync=False,
        )
        full.put_many(keys, data)
        start = time.perf_counter()
        full.save(full_path)
        full_save_ms = (time.perf_counter() - start) * 1000.0

    return {
        "dim": dim,
        "n_initial": n_initial,
        "n_new": n_new,
        "n_total": n_total,
        "initial_save_ms": round(initial_save_ms, 1),
        "full_save_10k_ms": round(full_save_ms, 1),
        "incremental_put_ms": round(incremental_put_ms, 1),
        "incremental_flush_ms": round(incremental_flush_ms, 1),
        "speedup_vs_full_save": round(
            full_save_ms / (incremental_put_ms + incremental_flush_ms), 1
        ),
        "existing_codes_reused": reused,
        "codes_encoded_on_put": encoded_on_put,
        "codes_encoded_on_flush": missing,
        "wal_mb": round(wal_mb, 3),
        "wal_ops": sorted(set(operations)),
        "replay_ms": round(replay_ms, 1),
        "replay_count": len(replayed),
        "snapshot_mb": round(snapshot_mb, 3),
        "bytes_per_vector": bytes_per_vector,
        "incremental_recall_10": round(incremental_recall, 4),
        "replay_recall_10": round(replay_recall, 4),
    }


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "incremental_compact_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
