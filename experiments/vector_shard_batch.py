"""Measure local ``VectorShardedDB`` batched search against per-query search.

The runner builds a small clustered or Gaussian corpus, trains vector-shard
routing, writes the shards, and measures ``search`` per query against
``search_batch(..., batch_queries=True)`` for each worker count and routing
probe count. Results include exact recall and confirm both paths return the
same keys.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _ram_gb,
    _rss_mb,
    exact_top_k,
)
from mycelium.vector_shard import (
    VectorShardedDB,
    partition_records,
    train_vector_shards,
)


def _key(index: int) -> str:
    return f"k{int(index):06d}"


def _corpus(args):
    rng = np.random.default_rng(args.seed)
    if args.corpus == "clustered":
        centers = rng.normal(size=(args.clusters, args.dim))
        labels = rng.integers(0, args.clusters, size=args.count)
        vectors = (
            centers[labels] + 0.25 * rng.normal(size=(args.count, args.dim))
        ).astype(np.float32)
        query_labels = rng.integers(0, args.clusters, size=args.queries)
        query = (
            centers[query_labels] + 0.25 * rng.normal(size=(args.queries, args.dim))
        ).astype(np.float32)
        name = "clustered-gaussian"
    else:
        vectors = rng.normal(size=(args.count, args.dim)).astype(np.float32)
        query = rng.normal(size=(args.queries, args.dim)).astype(np.float32)
        name = "synthetic-gaussian"
    truth = exact_top_k(vectors, query, args.k, chunk=4096)
    corpus = {
        "name": name,
        "count": int(args.count),
        "dim": int(args.dim),
        "queries": int(args.queries),
        "k": int(args.k),
        "shards": int(args.shards),
        "seed": int(args.seed),
    }
    if args.corpus == "clustered":
        corpus["clusters"] = int(args.clusters)
    return vectors, query, truth, corpus


def _summary(truth, hits, k: int) -> float:
    recalls = []
    for position, matches in enumerate(hits):
        expected = {_key(value) for value in truth[position][:k]}
        found = {match.key for match in matches[:k]}
        recalls.append(len(expected & found) / max(len(expected), 1))
    return round(float(np.mean(recalls)), 6) if recalls else 0.0


def _percentiles(latencies):
    ordered = np.sort(np.asarray(latencies, dtype=float))
    if not len(ordered):
        return 0.0, 0.0, 0.0, 0.0
    return (
        round(float(np.percentile(ordered, 50)), 4),
        round(float(np.percentile(ordered, 95)), 4),
        round(float(np.percentile(ordered, 99)), 4),
        round(float(ordered[-1]), 4),
    )


def _measure(db, query, truth, args, workers: int, nprobe: int):
    search_kwargs = (
        {"index_nprobe": args.index_nprobe}
        if args.index_nprobe is not None
        else {}
    )
    if args.warmup and len(query):
        db.search(
            query[0],
            k=args.k,
            nprobe=nprobe,
            search_workers=workers,
            **search_kwargs,
        )
        db.search_batch(
            [query[0]],
            k=args.k,
            nprobe=nprobe,
            search_workers=workers,
            batch_queries=True,
            **search_kwargs,
        )
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        started = time.perf_counter()
        per_query_hits = []
        latencies = []
        for vector in query:
            row_started = time.perf_counter()
            per_query_hits.append(
                db.search(
                    vector,
                    k=args.k,
                    nprobe=nprobe,
                    search_workers=workers,
                    **search_kwargs,
                )
            )
            latencies.append((time.perf_counter() - row_started) * 1000.0)
        per_query_s = time.perf_counter() - started
        started = time.perf_counter()
        batch_hits = db.search_batch(
            query,
            k=args.k,
            nprobe=nprobe,
            search_workers=workers,
            batch_queries=True,
            **search_kwargs,
        )
        batch_s = time.perf_counter() - started
    finally:
        if gc_was_enabled:
            gc.enable()
    p50, p95, p99, maximum = _percentiles(latencies)
    identical = len(per_query_hits) == len(batch_hits) and all(
        [match.key for match in left] == [match.key for match in right]
        and [match.shard for match in left] == [match.shard for match in right]
        for left, right in zip(per_query_hits, batch_hits)
    )
    return {
        "workers": int(workers),
        "nprobe": int(nprobe),
        "recall_at_k": _summary(truth, batch_hits, args.k),
        "matches_identical": bool(identical),
        "per_query_qps": round(len(query) / max(per_query_s, 1e-9), 2),
        "per_query_ms": round(per_query_s * 1000.0, 3),
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "max_ms": maximum,
        "batch_qps": round(len(query) / max(batch_s, 1e-9), 2),
        "batch_ms": round(batch_s * 1000.0, 3),
        "batch_speedup": round(per_query_s / max(batch_s, 1e-9), 3),
        "rss_mb": round(float(_rss_mb()), 1),
    }


def run(args) -> dict:
    if args.corpus not in ("clustered", "gaussian"):
        raise SystemExit(f"unknown corpus: {args.corpus}")
    if args.k <= 0 or args.queries <= 0 or args.count <= 0:
        raise SystemExit("count, queries, and k must be positive")
    if args.shards < 1 or args.shards > args.count:
        raise SystemExit("shards must be between 1 and count")
    if any(nprobe < 1 or nprobe > args.shards for nprobe in args.nprobes):
        raise SystemExit(f"nprobe must be between 1 and {args.shards}")
    if any(worker < 1 for worker in args.workers):
        raise SystemExit("workers must be positive integers")
    vectors, query, truth, corpus = _corpus(args)
    root = (
        Path(args.root)
        if args.root is not None
        else Path(tempfile.mkdtemp(prefix="mycelium-vector-shard-batch-"))
    )
    if args.root is not None:
        if root.exists():
            raise SystemExit(f"root already exists: {root}")
        root.mkdir(parents=True)
    started = time.perf_counter()
    spec = train_vector_shards(
        vectors, args.shards, dim=args.dim, seed=args.spec_seed
    )
    train_s = round(time.perf_counter() - started, 3)
    records = [
        (_key(index), vectors[index], {"i": index})
        for index in range(len(vectors))
    ]
    started = time.perf_counter()
    partition_records(spec, records[: min(20_000, len(records))])
    partition_s = round(time.perf_counter() - started, 4)
    started = time.perf_counter()
    spec.route_batch(query, nprobe=min(2, args.shards))
    route_batch_s = round(time.perf_counter() - started, 5)
    options = {"fsync": False}
    if args.index == "ivf" and args.nlist is not None:
        options["nlist"] = int(args.nlist)
    if args.compact:
        options["compact"] = True
    try:
        started = time.perf_counter()
        db = VectorShardedDB(root / "db", spec, index=args.index, **options)
        try:
            db.put_many(
                [record[0] for record in records],
                vectors,
                [record[2] for record in records],
            )
            db.flush()
            build_s = round(time.perf_counter() - started, 3)
            results = []
            for workers in args.workers:
                for nprobe in args.nprobes:
                    results.append(
                        _measure(db, query, truth, args, workers, nprobe)
                    )
        finally:
            db.close()
        started = time.perf_counter()
        loaded = VectorShardedDB.open(root / "db", readonly=True)
        try:
            open_s = round(time.perf_counter() - started, 3)
            count = len(loaded)
        finally:
            loaded.close()
    except Exception:
        if args.root is None:
            shutil.rmtree(root, ignore_errors=True)
        raise
    receipt = {
        "schema": "mycelium-vector-shard-batch@1",
        "corpus": corpus,
        "index": args.index,
        "compact": bool(args.compact),
        "spec_seed": int(args.spec_seed),
        "spec_hash": spec.spec_hash(),
        "count": int(count),
        "train_s": train_s,
        "partition_20k_s": partition_s,
        "route_batch_100_s": route_batch_s,
        "build_s": build_s,
        "open_s": open_s,
        "index_nprobe": args.index_nprobe,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
        },
        "runtime": {
            "python": platform.python_version(),
            "version": _code_version(),
            "native": os.environ.get("MYCELIUM_NATIVE", "auto"),
        },
        "results": results,
    }
    if args.root is None:
        shutil.rmtree(root, ignore_errors=True)
    return receipt


def _positive_ints(value: str) -> list[int]:
    try:
        values = [int(part) for part in value.split(",") if part]
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "expected comma-separated integers"
        ) from error
    if not values or any(item < 1 for item in values):
        raise argparse.ArgumentTypeError("values must be positive integers")
    return values


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus", choices=("clustered", "gaussian"), default="clustered"
    )
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--shards", type=int, default=8)
    parser.add_argument("--clusters", type=int, default=8)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--spec-seed", type=int, default=5)
    parser.add_argument("--workers", type=_positive_ints, default=[1, 2, 4])
    parser.add_argument("--nprobe", type=_positive_ints, default=[2])
    parser.add_argument("--index", choices=("flat", "ivf"), default="flat")
    parser.add_argument("--nlist", type=int)
    parser.add_argument("--index-nprobe", type=int)
    parser.add_argument("--compact", action="store_true")
    parser.add_argument("--no-warmup", action="store_true")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    args.nprobes = args.nprobe
    args.warmup = not args.no_warmup
    receipt = run(args)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
