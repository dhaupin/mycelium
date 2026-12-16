"""Measure WAL frame encoding and batch append overhead.

Run: python -m experiments.wal_batch_bench
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store import MyceliumKV
from mycelium.store.wal import encode_record

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"
N = 5000
DIM = 64
CODE_NBYTES = 93


def _median_seconds(function, runs: int = 3) -> float:
    samples = []
    for _ in range(runs):
        start = time.perf_counter()
        function()
        samples.append(time.perf_counter() - start)
    return sorted(samples)[len(samples) // 2]


def _records(n: int = N):
    keys = [f"k{index}" for index in range(n)]
    vector = np.linspace(-1.0, 1.0, DIM, dtype=np.float32)
    code = bytes(range(256))[:CODE_NBYTES]
    return {
        "put_many": {
            "op": "put_many",
            "items": [
                {"key": key, "vector": vector, "payload": None} for key in keys
            ],
        },
        "put_many_code": {
            "op": "put_many_code",
            "items": [
                {"key": key, "code": code, "payload": None} for key in keys
            ],
        },
    }


def _compact_put_many() -> dict:
    rng = np.random.default_rng(7)
    data = rng.normal(0, 1, (N, DIM))
    keys = [f"k{index}" for index in range(N)]

    def once():
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "compact.npz"
            store = MyceliumKV(
                DIM,
                compact=True,
                path=path,
                auto_flush=False,
                fsync=False,
            )
            store.put("seed", data[0])
            store.save(path)
            codec_encode = _median_seconds(
                lambda: store._codec.encode_batch(data), runs=3
            )
            start = time.perf_counter()
            store.put_many(keys, data)
            total = time.perf_counter() - start
            wal_bytes = (path.with_name("compact.npz.wal")).stat().st_size
        return total, codec_encode, wal_bytes

    samples = [once() for _ in range(3)]
    total, codec_encode, wal_bytes = sorted(samples)[len(samples) // 2]
    return {
        "total_ms": round(total * 1000.0, 1),
        "codec_encode_ms": round(codec_encode * 1000.0, 1),
        "wal_plus_state_ms": round((total - codec_encode) * 1000.0, 1),
        "wal_mb": round(wal_bytes / 1e6, 3),
    }


def _plain_put_many() -> dict:
    rng = np.random.default_rng(8)
    data = rng.normal(0, 1, (N, DIM))
    keys = [f"k{index}" for index in range(N)]

    def once():
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "plain.npz"
            store = MyceliumKV(
                DIM,
                compact=False,
                path=path,
                auto_flush=False,
                fsync=False,
            )
            start = time.perf_counter()
            store.put_many(keys, data)
            total = time.perf_counter() - start
            wal_bytes = (path.with_name("plain.npz.wal")).stat().st_size
        return total, wal_bytes

    samples = [once() for _ in range(3)]
    total, wal_bytes = sorted(samples)[len(samples) // 2]
    return {"total_ms": round(total * 1000.0, 1), "wal_mb": round(wal_bytes / 1e6, 3)}


def run() -> dict:
    records = _records()
    encode = {}
    for name, record in records.items():
        seconds = _median_seconds(lambda record=record: encode_record(record), runs=5)
        encode[name] = {
            "ms": round(seconds * 1000.0, 2),
            "bytes": len(encode_record(record)),
        }
    return {
        "schema": "mycelium-wal-batch-bench@1",
        "n": N,
        "dim": DIM,
        "code_nbytes": CODE_NBYTES,
        "encode": encode,
        "compact_put_many": _compact_put_many(),
        "plain_put_many": _plain_put_many(),
    }


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "t205_wal_batch.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
