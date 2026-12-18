"""Measure vector-shard training, routing, and partitioning on fixed corpora."""

from __future__ import annotations

import json
import time

import numpy as np

from mycelium.vector_shard import partition_records, train_vector_shards

SEED = 20261218
SPEC_SEED = 5


def main() -> int:
    rng = np.random.default_rng(SEED)
    centers = rng.normal(size=(8, 64))
    labels = rng.integers(0, 8, size=50_000)
    vectors = (
        centers[labels] + 0.25 * rng.normal(size=(50_000, 64))
    ).astype(np.float32)
    query_labels = rng.integers(0, 8, size=100)
    queries = (
        centers[query_labels] + 0.25 * rng.normal(size=(100, 64))
    ).astype(np.float32)
    gaussian = rng.normal(size=(100_000, 64)).astype(np.float32)

    result = {"schema": "mycelium-vector-shard-routing@1"}
    started = time.perf_counter()
    spec = train_vector_shards(vectors, 8, dim=64, seed=SPEC_SEED, iterations=25)
    result["train_50k_clustered_s"] = round(time.perf_counter() - started, 4)
    result["spec_hash_50k_clustered"] = spec.spec_hash()
    started = time.perf_counter()
    gaussian_spec = train_vector_shards(
        gaussian, 8, dim=64, seed=11, iterations=25
    )
    result["train_100k_gaussian_s"] = round(time.perf_counter() - started, 4)
    result["spec_hash_100k_gaussian"] = gaussian_spec.spec_hash()
    del gaussian
    started = time.perf_counter()
    for query in queries:
        spec.route(query, nprobe=2)
    result["route_loop_100_s"] = round(time.perf_counter() - started, 5)
    route_batch = getattr(spec, "route_batch", None)
    if route_batch is not None:
        started = time.perf_counter()
        route_batch(queries, nprobe=2)
        result["route_batch_100_s"] = round(time.perf_counter() - started, 5)
    records = [
        (f"k{index:06d}", vectors[index], {"i": index})
        for index in range(20_000)
    ]
    started = time.perf_counter()
    partition_records(spec, records)
    result["partition_20k_s"] = round(time.perf_counter() - started, 4)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
