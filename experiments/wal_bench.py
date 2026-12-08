"""Measure write-ahead-log overhead and replay time.

Run: python -m experiments.wal_bench
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store import MyceliumKV
from mycelium.store.wal import read_records

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"


def _elapsed(function):
    start = time.perf_counter()
    result = function()
    return result, time.perf_counter() - start


def run():
    rng = np.random.default_rng(13)
    n = 5000
    dim = 32
    data = rng.normal(0, 1, (n, dim))
    keys = [f"k{i}" for i in range(n)]
    report = {"n": n, "dim": dim}

    with tempfile.TemporaryDirectory() as temporary:
        temporary = Path(temporary)

        memory = MyceliumKV(dim, auto_flush=False, log=False)
        _, seconds = _elapsed(
            lambda: [memory.put(key, vector) for key, vector in zip(keys, data)]
        )
        report["put_us_memory"] = round(seconds / n * 1e6, 2)

        wal = MyceliumKV(
            dim,
            path=temporary / "wal.npz",
            auto_flush=False,
            log=True,
            fsync=False,
        )
        _, seconds = _elapsed(
            lambda: [wal.put(key, vector) for key, vector in zip(keys, data)]
        )
        report["put_us_wal"] = round(seconds / n * 1e6, 2)
        report["wal_mb"] = round(
            (temporary / "wal.npz.wal").stat().st_size / 1e6, 3
        )

        _, seconds = _elapsed(wal.flush)
        report["flush_ms"] = round(seconds * 1000.0, 1)
        report["wal_bytes_after_flush"] = (temporary / "wal.npz.wal").stat().st_size
        report["snapshot_mb"] = round(
            (temporary / "wal.npz").stat().st_size / 1e6, 3
        )

        crash = MyceliumKV(
            dim,
            path=temporary / "crash.npz",
            auto_flush=False,
            log=True,
            fsync=False,
        )
        crash.flush()
        for key, vector in zip(keys, data):
            crash.put(key, vector)
        loaded, seconds = _elapsed(
            lambda: MyceliumKV.load(temporary / "crash.npz", fsync=False)
        )
        report["replay_ms"] = round(seconds * 1000.0, 1)
        report["replayed_keys"] = len(loaded)

        sync_n = 200
        sync = MyceliumKV(
            dim,
            path=temporary / "sync.npz",
            auto_flush=False,
            log=True,
            fsync=True,
        )
        _, seconds = _elapsed(
            lambda: [
                sync.put(key, vector)
                for key, vector in zip(keys[:sync_n], data[:sync_n])
            ]
        )
        report["fsync_n"] = sync_n
        report["put_us_wal_fsync"] = round(seconds / sync_n * 1e6, 2)

        batch = MyceliumKV(
            dim,
            path=temporary / "batch.npz",
            auto_flush=False,
            log=True,
            fsync=False,
        )
        _, seconds = _elapsed(lambda: batch.put_many(keys, data))
        report["put_many_ms"] = round(seconds * 1000.0, 1)
        report["put_many_us_per_vector"] = round(seconds / n * 1e6, 2)
        report["wal_mb_put_many"] = round(
            (temporary / "batch.npz.wal").stat().st_size / 1e6, 3
        )
        _, seconds = _elapsed(
            lambda: sum(1 for _ in read_records(temporary / "batch.npz.wal"))
        )
        report["parse_ms"] = round(seconds * 1000.0, 1)

        batch_sync = MyceliumKV(
            dim,
            path=temporary / "batch_sync.npz",
            auto_flush=False,
            log=True,
            fsync=True,
        )
        _, seconds = _elapsed(lambda: batch_sync.put_many(keys, data))
        report["put_many_fsync_ms"] = round(seconds * 1000.0, 1)
        report["put_many_fsync_us_per_vector"] = round(seconds / n * 1e6, 2)

        dim64 = 64
        data64 = rng.normal(0, 1, (n, dim64))
        keys64 = [f"c{i}" for i in range(n)]
        compact_path = temporary / "compact.npz"
        compact = MyceliumKV(
            dim64,
            index="flat",
            compact=True,
            path=compact_path,
            auto_flush=False,
            fsync=False,
        )
        compact.put("seed", data64[0])
        compact.save(compact_path)
        _, seconds = _elapsed(lambda: compact.put_many(keys64, data64))
        report["compact_put_many_ms"] = round(seconds * 1000.0, 1)
        report["compact_wal_mb"] = round(
            (temporary / "compact.npz.wal").stat().st_size / 1e6, 3
        )
        loaded_compact, seconds = _elapsed(
            lambda: MyceliumKV.load(compact_path, fsync=False)
        )
        report["compact_load_ms"] = round(seconds * 1000.0, 1)
        _, seconds = _elapsed(
            lambda: sum(1 for _ in read_records(temporary / "compact.npz.wal"))
        )
        report["compact_parse_ms"] = round(seconds * 1000.0, 1)
        report["compact_keys"] = len(loaded_compact)
    return report


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "wal_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
