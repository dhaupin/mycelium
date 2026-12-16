"""Measure the exact flat index with float32 and float64 rows.

``FlatIndex`` used to cast every float32 row to float64, doubling the matrix
and forcing the slower f64 native scan. This harness isolates that choice on
the same rows and verifies the top-1 result before reporting latency.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mycelium.store import l2, native  # noqa: E402
from mycelium.store.kv import FlatIndex  # noqa: E402


def percentile(values, fraction: float) -> float:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def rss_mb() -> float:
    try:
        with open("/proc/self/status", encoding="utf-8") as handle:
            for line in handle:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024.0, 1)
    except OSError:
        pass
    return 0.0


def measure(index: FlatIndex, queries: np.ndarray, k: int) -> dict:
    index.search(queries[0], k=k)
    latencies = []
    for query in queries:
        started = time.perf_counter()
        index.search(query, k=k)
        latencies.append((time.perf_counter() - started) * 1000.0)
    return {
        "p50_ms": round(percentile(latencies, 0.50), 3),
        "p95_ms": round(percentile(latencies, 0.95), 3),
        "p99_ms": round(percentile(latencies, 0.99), 3),
        "max_ms": round(max(latencies), 3),
        "matrix_dtype": str(index._matrix.dtype),
        "matrix_bytes": int(index._matrix.nbytes),
    }


def run(args) -> dict:
    rng = np.random.default_rng(args.seed)
    matrix = rng.normal(size=(args.count, args.dim)).astype(np.float32)
    queries = rng.normal(size=(args.queries, args.dim)).astype(np.float32)

    float32 = FlatIndex(args.dim)
    float32.add(matrix)
    result32 = measure(float32, queries, args.k)

    float64 = FlatIndex(args.dim)
    float64.add(matrix)
    float64._vectors = [vector.astype(np.float64) for vector in float64._vectors]
    float64._matrix = None
    result64 = measure(float64, queries, args.k)

    ids32, _ = l2.nearest_arrays(float32._matrix, queries[0], args.k)
    ids64, _ = l2.nearest_arrays(float64._matrix, queries[0], args.k)
    if ids32.tolist() != ids64.tolist():
        raise SystemExit("float32 and float64 flat scans disagree on top-k")

    return {
        "schema": "mycelium-flat-dtype-bench@1",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus": {
            "name": "synthetic-gaussian",
            "count": args.count,
            "dim": args.dim,
            "queries": args.queries,
            "seed": args.seed,
            "synthetic": True,
        },
        "runtime": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "native": native.mode(),
            "platform": platform.platform(),
            "cores": len(os.sched_getaffinity(0)),
        },
        "k": args.k,
        "float32": result32,
        "float64": result64,
        "speedup_p50": round(result64["p50_ms"] / result32["p50_ms"], 3),
        "rss_mb": rss_mb(),
        "top_k_agrees": True,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=2_000_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=50)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--out", type=Path, default=Path("labs/data/t207_flat_dtype.json")
    )
    args = parser.parse_args()
    receipt = run(args)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps(receipt, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
