"""Measure packed-codec batch encode/decode and compact WAL replay.

Run: python -m experiments.codec_batch_bench

The scalar columns call the per-vector codec methods directly. The batch
columns use the vectorized codec path. The compact WAL columns compare the
same ``put_many``/``load`` path with and without the batch methods.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store import MyceliumKV
from mycelium.store.d4_index import D4ProductQuantizer
from mycelium.store.e8_index import E8ProductQuantizer
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedResidualE8Codec,
)

OUT = Path(__file__).resolve().parent.parent / "labs" / "data"
N = 5000
DIM = 64
SEED = 1


def _elapsed(function):
    started = time.perf_counter()
    result = function()
    return result, time.perf_counter() - started


def _us_per_vector(seconds: float) -> float:
    return round(seconds / N * 1e6, 2)


def _codec_bench(name: str, codec) -> dict:
    rng = np.random.default_rng(SEED)
    data = rng.normal(size=(N, DIM))
    codec.fit(data)
    scalar_codes, scalar_encode = _elapsed(
        lambda: [codec.encode(vector) for vector in data]
    )
    batch_codes, batch_encode = _elapsed(lambda: codec.encode_batch(data))
    if scalar_codes != batch_codes:
        raise AssertionError(f"{name} batch encode differs from scalar")
    scalar_decoded, scalar_decode = _elapsed(
        lambda: [codec.decode(code) for code in scalar_codes]
    )
    batch_decoded, batch_decode = _elapsed(
        lambda: codec.decode_batch(batch_codes)
    )
    if not np.array_equal(np.asarray(scalar_decoded), batch_decoded):
        raise AssertionError(f"{name} batch decode differs from scalar")
    return {
        "code_nbytes": codec.nbytes,
        "scalar_encode_us": _us_per_vector(scalar_encode),
        "batch_encode_us": _us_per_vector(batch_encode),
        "encode_speedup": round(scalar_encode / batch_encode, 1),
        "scalar_decode_us": _us_per_vector(scalar_decode),
        "batch_decode_us": _us_per_vector(batch_decode),
        "decode_speedup": round(scalar_decode / batch_decode, 1),
    }


def _pq_bench(name: str, quantizer) -> dict:
    rng = np.random.default_rng(SEED)
    data = rng.normal(size=(N, DIM))
    quantizer.fit(data)
    scalar_codes, scalar_encode = _elapsed(
        lambda: [quantizer.encode(vector) for vector in data]
    )
    batch_codes, batch_encode = _elapsed(
        lambda: quantizer.encode_batch(data)
    )
    expected_codes = [np.asarray(code).tolist() for code in scalar_codes]
    if np.asarray(batch_codes).tolist() != expected_codes:
        raise AssertionError(f"{name} batch encode differs from scalar")
    scalar_decoded, scalar_decode = _elapsed(
        lambda: [quantizer.decode(code) for code in scalar_codes]
    )
    batch_decoded, batch_decode = _elapsed(
        lambda: quantizer.decode_batch(batch_codes, dtype=float)
    )
    if not np.array_equal(np.asarray(scalar_decoded), batch_decoded):
        raise AssertionError(f"{name} batch decode differs from scalar")
    return {
        "scalar_encode_ms": round(scalar_encode * 1000.0, 1),
        "batch_encode_ms": round(batch_encode * 1000.0, 1),
        "encode_speedup": round(scalar_encode / batch_encode, 1),
        "scalar_decode_ms": round(scalar_decode * 1000.0, 1),
        "batch_decode_ms": round(batch_decode * 1000.0, 1),
        "decode_speedup": round(scalar_decode / batch_decode, 1),
    }


def _compact_wal() -> dict:
    rng = np.random.default_rng(SEED)
    data = rng.normal(size=(N, DIM))
    keys = [f"c{index}" for index in range(N)]
    with tempfile.TemporaryDirectory() as temporary:
        path = Path(temporary) / "compact.npz"
        store = MyceliumKV(
            DIM,
            index="flat",
            compact=True,
            path=path,
            auto_flush=False,
            fsync=False,
        )
        store.put("seed", data[0])
        store.save(path)
        _, put_seconds = _elapsed(lambda: store.put_many(keys, data))
        _, load_seconds = _elapsed(lambda: MyceliumKV.load(path, fsync=False))
        return {
            "put_many_ms": round(put_seconds * 1000.0, 1),
            "put_many_us_per_vector": _us_per_vector(put_seconds),
            "load_ms": round(load_seconds * 1000.0, 1),
            "wal_mb": round((path.with_name("compact.npz.wal")).stat().st_size / 1e6, 3),
            "base_snapshot_mb": round(path.stat().st_size / 1e6, 3),
        }


def _scalar_batch_methods():
    original_encode = PackedResidualE8Codec.encode_batch
    original_decode = PackedResidualE8Codec.decode_batch

    def encode_batch(self, vectors):
        array = np.asarray(vectors, dtype=float)
        return [self.encode(vector) for vector in array]

    def decode_batch(self, codes):
        return np.asarray([self.decode(code) for code in codes])

    PackedResidualE8Codec.encode_batch = encode_batch
    PackedResidualE8Codec.decode_batch = decode_batch
    return original_encode, original_decode


def run() -> dict:
    codecs = {
        "packed-d4": PackedD4Codec(DIM, 6),
        "packed-e8": PackedE8Codec(DIM, 6),
        "packed-residual-e8": PackedResidualE8Codec(DIM, 6, 5),
    }
    original_encode, original_decode = _scalar_batch_methods()
    try:
        scalar_wal = _compact_wal()
    finally:
        PackedResidualE8Codec.encode_batch = original_encode
        PackedResidualE8Codec.decode_batch = original_decode
    batch_wal = _compact_wal()
    return {
        "schema": "mycelium-codec-batch-bench@1",
        "n": N,
        "dim": DIM,
        "seed": SEED,
        "codecs": {
            name: _codec_bench(name, codec) for name, codec in codecs.items()
        },
        "pq": {
            "d4": _pq_bench("d4", D4ProductQuantizer(DIM, affine=True)),
            "e8": _pq_bench("e8", E8ProductQuantizer(DIM, affine=True)),
        },
        "compact_wal": {
            "scalar": scalar_wal,
            "batch": batch_wal,
            "put_many_speedup": round(
                scalar_wal["put_many_ms"] / batch_wal["put_many_ms"], 1
            ),
            "load_speedup": round(
                scalar_wal["load_ms"] / batch_wal["load_ms"], 1
            ),
        },
    }


def main() -> None:
    report = run()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "t204_codec_batch.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
