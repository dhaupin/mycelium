"""Measure repeated small batch search with bounded and cached ShardedSearch.

This is a small synthetic benchmark. It builds a temporary local shard set,
then alternates the default bounded handle (reloads every group per batch) and
the opt-in ``resident_cache=True`` handle (reuses loaded groups). The first
batch warms the cache; later batches measure the repeated serving path.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import statistics
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium.store.sharding import ShardedDB, ShardedSearch


def _shape(rows) -> list[list[tuple[str, int, float]]]:
    return [
        [(match.key, match.shard, float(match.distance)) for match in matches]
        for matches in rows
    ]


def _digest(batches) -> str:
    encoded = json.dumps(
        [_shape(rows) for rows in batches], separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _build(root: Path, args) -> tuple[list[list[np.ndarray]], list]:
    database = ShardedDB(
        root,
        dim=args.dim,
        shards=args.shards,
        index="flat",
        compact=False,
    )
    rng = np.random.default_rng(args.seed)
    keys = [f"key-{index:06d}" for index in range(args.count)]
    vectors = rng.normal(size=(len(keys), args.dim)).astype(np.float32)
    try:
        database.put_many(keys, vectors)
        database.flush()
    finally:
        database.close()

    queries = [
        rng.normal(size=(args.queries, args.dim)).astype(np.float32)
        for _ in range(args.batches)
    ]
    expected_db = ShardedDB(root, readonly=True)
    try:
        expected = [
            expected_db.search_batch(batch, k=args.k) for batch in queries
        ]
    finally:
        expected_db.close()
    return queries, expected


def _run_handle(root: Path, args, queries, *, resident_cache: bool):
    search = ShardedSearch(
        root,
        load_vectors=True,
        resident_shards=args.resident_shards,
        search_workers=args.search_workers,
        verify_checksums=not args.no_verify_checksums,
        resident_cache=resident_cache,
    )
    batch_ms = []
    loaded_shards = []
    cache_hits = []
    outputs = []
    try:
        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            for batch in queries:
                started = time.perf_counter()
                rows = search.search_batch(batch, k=args.k)
                batch_ms.append((time.perf_counter() - started) * 1000.0)
                outputs.append(rows)
                loaded_shards.append(search.last_timing["loaded_shards"])
                cache_hits.append(search.last_timing["cache_hits"])
        finally:
            if gc_was_enabled:
                gc.enable()
        stats = search.stats()
    finally:
        search.close()
    warm_ms = batch_ms[1:] or batch_ms
    return {
        "batch_ms": [round(value, 4) for value in batch_ms],
        "cold_batch_ms": round(batch_ms[0], 4),
        "warm_batch_median_ms": round(statistics.median(warm_ms), 4),
        "total_ms": round(sum(batch_ms), 4),
        "loaded_shards": loaded_shards,
        "cache_hits": cache_hits,
        "cached_shards_after": stats["cached_shards"],
        "digest": _digest(outputs),
    }


def run(args) -> dict:
    with tempfile.TemporaryDirectory(prefix="mycelium-shard-cache-") as tmp:
        root = Path(tmp) / "shards"
        queries, expected = _build(root, args)
        expected_digest = _digest(expected)
        rounds = []
        for number in range(1, args.rounds + 1):
            order = (
                ["bounded", "cached"]
                if number % 2
                else ["cached", "bounded"]
            )
            results = {}
            for mode in order:
                results[mode] = _run_handle(
                    root,
                    args,
                    queries,
                    resident_cache=mode == "cached",
                )
            rounds.append({"round": number, "order": order, **results})
        outputs_match = all(
            round_result["bounded"]["digest"] == expected_digest
            and round_result["cached"]["digest"] == expected_digest
            for round_result in rounds
        )
        bounded_totals = [
            round_result["bounded"]["total_ms"] for round_result in rounds
        ]
        cached_totals = [
            round_result["cached"]["total_ms"] for round_result in rounds
        ]
        warm_speedups = [
            round_result["bounded"]["warm_batch_median_ms"]
            / max(round_result["cached"]["warm_batch_median_ms"], 1e-9)
            for round_result in rounds
        ]
        total_speedups = [
            bounded / max(cached, 1e-9)
            for bounded, cached in zip(bounded_totals, cached_totals)
        ]
        return {
            "schema": "mycelium-sharded-search-cache-speed@1",
            "config": {
                "shards": args.shards,
                "count": args.count,
                "dim": args.dim,
                "queries_per_batch": args.queries,
                "batches": args.batches,
                "rounds": args.rounds,
                "resident_shards": args.resident_shards,
                "search_workers": args.search_workers,
                "k": args.k,
                "seed": args.seed,
                "verify_checksums": not args.no_verify_checksums,
            },
            "outputs_match": outputs_match,
            "bounded_median_total_ms": round(
                statistics.median(bounded_totals), 4
            ),
            "cached_median_total_ms": round(
                statistics.median(cached_totals), 4
            ),
            "total_speedup_median": round(
                statistics.median(total_speedups), 4
            ),
            "warm_batch_speedup_median": round(
                statistics.median(warm_speedups), 4
            ),
            "warm_batch_speedup_range": [
                round(min(warm_speedups), 4),
                round(max(warm_speedups), 4),
            ],
            "expected_digest": expected_digest,
            "rounds": rounds,
        }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=int, default=8)
    parser.add_argument("--count", type=int, default=40000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=2)
    parser.add_argument("--batches", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--resident-shards", type=int, default=2)
    parser.add_argument("--search-workers", type=int, default=1)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--no-verify-checksums", action="store_true")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    if args.batches < 2:
        parser.error("--batches must be at least 2 to measure a warm repeat")
    receipt = run(args)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
