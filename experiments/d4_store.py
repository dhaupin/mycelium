"""Benchmark the D4 cell index and D4 product quantizer.

Run: python -m experiments.d4_store
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np

from mycelium.store import D4IVFPQIndex, D4Index, D4PQIndex, D4ProductQuantizer

OUT = Path(__file__).resolve().parent / "out"


def clustered(rng, n, dim, centers, spread, scale):
    centers_arr = rng.uniform(-scale, scale, (centers, dim))
    labels = rng.integers(0, centers, n)
    return centers_arr[labels] + rng.normal(0, spread, (n, dim))


def _measure(index, queries, data, k=10, **search_kwargs):
    truths = [
        set(np.argsort(np.sum((data - query) ** 2, axis=1))[:k].tolist())
        for query in queries
    ]
    hits = 0
    candidates = 0
    scanned = 0
    tracks_scanned = hasattr(index, "last_scanned")
    t0 = time.time()
    for query, truth in zip(queries, truths):
        found, _ = index.search(query, k=k, **search_kwargs)
        hits += len(truth & set(found))
        candidates += index.last_candidate_count
        if tracks_scanned:
            scanned += index.last_scanned
    elapsed = time.time() - t0
    result = {
        "recall": round(hits / (k * len(queries)), 4),
        "avg_candidates": round(candidates / len(queries), 2),
        "candidate_fraction": round(candidates / len(queries) / len(data), 5),
        "ms_per_query": round(elapsed / len(queries) * 1000, 3),
    }
    if tracks_scanned:
        result["avg_scanned"] = round(scanned / len(queries), 2)
        result["scanned_fraction"] = round(scanned / len(queries) / len(data), 5)
    return result


def _brute_ms(queries, data, k=10):
    t0 = time.time()
    for query in queries:
        np.argsort(np.sum((data - query) ** 2, axis=1))[:k]
    return round((time.time() - t0) / len(queries) * 1000, 3)


def run_benchmark(n4=20000, q4=300, n64=10000, q64=200, seed=7):
    rng = np.random.default_rng(seed)

    data4 = clustered(rng, n4, 4, 80, 0.35, 3.0)
    queries4 = clustered(rng, q4, 4, 80, 0.35, 3.0)
    index4 = D4Index(probes=1.5).add(data4, list(range(n4)))
    four = {"n": n4, "queries": q4, "brute_ms": _brute_ms(queries4, data4)}
    for probes in (0.0, 1.5, 2.5):
        four[f"probes_{probes}"] = _measure(
            index4, queries4, data4, probes=probes
        )

    data64 = clustered(rng, n64, 64, 100, 0.25, 2.0)
    queries64 = clustered(rng, q64, 64, 100, 0.25, 2.0)
    pq = D4ProductQuantizer(64, affine=True).fit(data64)
    index64 = D4PQIndex(64, candidates=300, affine=True).add(
        data64, list(range(n64))
    )

    sample = data64[:1000]
    code_bits = [
        sum(int(key).bit_length() for key in pq.encode(vector)) for vector in sample
    ]
    mean_bits = round(float(np.mean(code_bits)), 1)
    six = {
        "n": n64,
        "queries": q64,
        "dim": 64,
        "blocks": 16,
        "reconstruction_mse": round(pq.reconstruction_mse(sample), 4),
        "mean_code_bits": mean_bits,
        "raw_bits_float32": 64 * 32,
        "compression_ratio": round(64 * 32 / mean_bits, 2),
        "brute_ms": _brute_ms(queries64, data64),
    }
    for cap in (100, 300):
        six[f"adc_{cap}"] = _measure(
            index64, queries64, data64, candidates=cap, mode="adc"
        )
    six["voting_300"] = _measure(
        index64, queries64, data64, candidates=300, probes=1.5, mode="voting"
    )

    scaling = {}
    for n in (20000, 100000, 400000):
        data = clustered(rng, n, 4, 80, 0.35, 3.0)
        queries = clustered(rng, 100, 4, 80, 0.35, 3.0)
        index = D4Index(probes=2.5).add(data, list(range(n)))
        row = _measure(index, queries, data, probes=2.5)
        row["brute_ms"] = _brute_ms(queries, data)
        scaling[str(n)] = row

    ivf = D4IVFPQIndex(
        64, nlist=128, nprobe=8, candidates=300, affine=True, seed=seed
    ).fit(data64)
    ivf.add(data64, list(range(n64)))
    ivf_report = {
        "n": n64,
        "queries": q64,
        "nlist": 128,
        "candidates": 300,
        "brute_ms": _brute_ms(queries64, data64),
    }
    for nprobe in (1, 2, 4, 8):
        ivf_report[f"nprobe_{nprobe}"] = _measure(
            ivf, queries64, data64, nprobe=nprobe, candidates=300
        )

    ivf_scaling = {}
    for n in (10000, 40000):
        data = clustered(rng, n, 64, 100, 0.25, 2.0)
        queries = clustered(rng, 150, 64, 100, 0.25, 2.0)
        nlist = 128 if n <= 20000 else 256
        index = D4IVFPQIndex(
            64, nlist=nlist, nprobe=8, candidates=300, affine=True, seed=seed
        )
        index.fit(data).add(data, list(range(n)))
        row = _measure(index, queries, data, nprobe=8, candidates=300)
        row["brute_ms"] = _brute_ms(queries, data)
        row["nlist"] = nlist
        ivf_scaling[str(n)] = row

    return {
        "index_4d": four,
        "scaling_4d": scaling,
        "pq_64d": six,
        "ivf_64d": ivf_report,
        "ivf_scaling": ivf_scaling,
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    report = run_benchmark()
    (OUT / "d4_store_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
