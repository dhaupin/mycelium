"""Measure batched packed-codec encode, decode, and scalar teleport speed.

Run:
    PYTHONPATH=. python experiments/codec_speed_bench.py
    PYTHONPATH=. python experiments/codec_speed_bench.py --count 5000 --trials 3
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import platform
import sys
import time

import numpy as np

import mycelium
from mycelium.lattice import d4, e8
from mycelium.store.packed import (
    PackedD4Codec,
    PackedE8Codec,
    PackedResidualE8Codec,
)

SCHEMA = "mycelium-codec-speed@1"


def _timed_ms(function, trials: int):
    samples = []
    was_enabled = gc.isenabled()
    gc.disable()
    try:
        result = None
        for _ in range(trials):
            started = time.perf_counter()
            result = function()
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if was_enabled:
            gc.enable()
    return round(min(samples), 4), result


def _scalar_timing(codec, vectors, codes, samples: int):
    count = min(samples, len(vectors))
    if count <= 0:
        return 0.0, 0.0
    started = time.perf_counter()
    for index in range(count):
        codec.encode(vectors[index])
    encode_ms = (time.perf_counter() - started) * 1000.0
    started = time.perf_counter()
    for index in range(count):
        codec.decode(codes[index])
    decode_ms = (time.perf_counter() - started) * 1000.0
    return round(encode_ms, 4), round(decode_ms, 4)


def _digest(codes) -> str:
    digest = hashlib.sha256()
    for code in codes:
        digest.update(code)
    return digest.hexdigest()


def benchmark(
    count: int = 20_000,
    dim: int = 64,
    trials: int = 5,
    seed: int = 0,
    scalar_samples: int = 1000,
) -> dict:
    if count <= 0 or dim <= 0 or trials <= 0:
        raise ValueError("count, dim, and trials must be positive")
    if dim % 8:
        raise ValueError("this benchmark uses an 8-aligned dim")
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim))
    configs = [
        ("packed-d4", PackedD4Codec(dim, bits=6)),
        ("packed-e8", PackedE8Codec(dim, bits=6)),
        ("packed-residual-e8", PackedResidualE8Codec(dim, base_bits=6, residual_bits=5)),
    ]
    results = []
    for name, codec in configs:
        fit_ms, _ = _timed_ms(lambda codec=codec: codec.fit(vectors), max(1, min(trials, 3)))
        encode_ms, codes = _timed_ms(lambda codec=codec: codec.encode_batch(vectors), trials)
        decode_ms, decoded = _timed_ms(lambda codec=codec: codec.decode_batch(codes), trials)
        scalar_encode_ms, scalar_decode_ms = _scalar_timing(
            codec, vectors, codes, scalar_samples
        )
        sample_count = min(32, count)
        scalar_parity = all(
            codec.encode(vectors[index]) == codes[index]
            for index in range(sample_count)
        )
        decoded_parity = all(
            np.allclose(
                codec.decode(codes[index]),
                decoded[index],
                rtol=0.0,
                atol=0.0,
            )
            for index in range(sample_count)
        )
        results.append(
            {
                "name": name,
                "nbytes": codec.nbytes,
                "compression_ratio": round(float(codec.compression_ratio), 6),
                "fit_ms": fit_ms,
                "encode_batch_ms": encode_ms,
                "decode_batch_ms": decode_ms,
                "encode_batch_per_1k_ms": round(encode_ms * 1000.0 / count, 4),
                "decode_batch_per_1k_ms": round(decode_ms * 1000.0 / count, 4),
                "scalar_encode_samples": min(scalar_samples, count),
                "scalar_encode_ms": scalar_encode_ms,
                "scalar_decode_ms": scalar_decode_ms,
                "scalar_encode_per_1k_ms": round(
                    scalar_encode_ms * 1000.0 / max(1, min(scalar_samples, count)), 4
                ),
                "scalar_decode_per_1k_ms": round(
                    scalar_decode_ms * 1000.0 / max(1, min(scalar_samples, count)), 4
                ),
                "batch_scalar_parity": bool(scalar_parity),
                "batch_decode_parity": bool(decoded_parity),
                "codes_sha256": _digest(codes),
            }
        )

    d4_points = rng.normal(size=(count * (dim // 4), 4))
    e8_points = rng.normal(size=(count * (dim // 8), 8))
    d4_ms, _ = _timed_ms(lambda: d4.quantize_batch(d4_points), trials)
    e8_ms, _ = _timed_ms(lambda: e8.quantize_batch(e8_points), trials)
    return {
        "schema": SCHEMA,
        "version": mycelium.__version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "corpus": {
            "name": "synthetic-gaussian",
            "count": count,
            "dim": dim,
            "seed": seed,
            "trials": trials,
            "scalar_samples": scalar_samples,
        },
        "latency": {
            "d4_quantize_batch_ms": d4_ms,
            "d4_points": int(len(d4_points)),
            "e8_quantize_batch_ms": e8_ms,
            "e8_points": int(len(e8_points)),
        },
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--scalar-samples", type=int, default=1000)
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args(argv)
    report = benchmark(
        count=args.count,
        dim=args.dim,
        trials=args.trials,
        seed=args.seed,
        scalar_samples=args.scalar_samples,
    )
    text = json.dumps(report, indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            handle.write(text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
