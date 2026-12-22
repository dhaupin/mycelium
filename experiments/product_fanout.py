"""Measure product ``ShardedDB`` fanout on an existing shard set.

``stream_scale.py`` measures a benchmark-owned bounded fanout. This runner opens
the same shards through the product handle, so ``search_workers`` is exercised
by ``ShardedDB.search`` rather than by the experiment loop. Pass
``--resident-shards N`` to measure ``ShardedSearch`` instead; that keeps only
N shards decoded at a time and is the path for full-vector 10M sets. Add
``--batch-queries`` to send the whole query list to each shard's
``nearest_batch`` and measure batch throughput. ``--resident-cache`` opts in
to retaining loaded groups across batches; after a full fanout, memory equals
an all-shard handle.

The shard directory is the ``mycelium-shard-manifest@1`` output from
``experiments.stream_scale``. Queries and exact truth come from the same corpus
arguments as the builder. With ``--index-only`` the runner opens graph shards
with ``load_vectors=False`` for search-only fanout.
"""

from __future__ import annotations

import argparse
import gc
import json
import os
import platform
import time
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _file_sha256,
    _ram_gb,
    _rss_mb,
)
from experiments.stream_scale import (
    _hdf5_chunks,
    _hdf5_query,
    _preflight_hdf5,
    _synthetic_block,
    _synthetic_chunks,
    exact_top_k_stream,
)
from mycelium.store.sharding import ShardedDB, ShardedSearch


def _queries_and_truth(args):
    if args.corpus == "synthetic":
        dim = int(args.dim)
        count = int(args.count)
        query = _synthetic_block(args.seed + 1, 0, args.queries, dim)
        factory = lambda: _synthetic_chunks(count, dim, args.batch, args.seed)
        corpus = {
            "name": "synthetic-gaussian",
            "dim": dim,
            "count": count,
            "synthetic": True,
            "seed": int(args.seed),
        }
        truth = None
    else:
        path = Path(args.data_dir)
        if not path.is_file():
            raise SystemExit(f"product fanout needs an HDF5 file: {path}")
        full, dim, count = _preflight_hdf5(path, args.count, args.queries, args.k)
        query, truth = _hdf5_query(path, args.queries, args.k, count)
        corpus = {
            "name": args.corpus if count == full else f"{args.corpus}-subset",
            "dim": dim,
            "count": count,
            "synthetic": False,
            "sha256": _file_sha256(path),
        }
        if count != full:
            corpus["subset"] = True
        factory = lambda: _hdf5_chunks(path, count, args.batch)
    if truth is None:
        truth = exact_top_k_stream(factory, query, args.k, args.exact_chunk)
    return np.asarray(query, dtype=np.float32), np.asarray(truth), corpus


def _search_kwargs(index: str, args) -> dict:
    if index == "graph":
        return {"ef_search": int(args.ef_search)}
    if index in ("ivf", "e8ivf") and args.nprobe is not None:
        return {"nprobe": int(args.nprobe)}
    return {}


def _summary(
    query, truth, hits, latencies, k: int, workers: int, load_s: float | None = None
) -> dict:
    recalls = []
    for position, matches in enumerate(hits):
        expected = {str(int(value)) for value in truth[position][:k]}
        actual = {match.key for match in matches[:k]}
        recalls.append(len(expected.intersection(actual)) / max(1, len(expected)))
    ordered = np.sort(np.asarray(latencies, dtype=float))
    elapsed = sum(latencies) / 1000
    if len(ordered):
        p50 = round(float(np.percentile(ordered, 50)), 4)
        p95 = round(float(np.percentile(ordered, 95)), 4)
        p99 = round(float(np.percentile(ordered, 99)), 4)
        maximum = round(float(ordered[-1]), 4)
    else:
        p50 = p95 = p99 = maximum = 0.0
    result = {
        "workers": workers,
        "recall_at_k": round(float(np.mean(recalls)), 6) if recalls else 0.0,
        "qps": round(len(query) / max(elapsed, 1e-9), 2),
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "max_ms": maximum,
    }
    if load_s is not None:
        result["load_s"] = round(float(load_s), 3)
    return result


def _summary_batch(
    query, truth, hits, k: int, workers: int, timing: dict
) -> dict:
    recalls = []
    for position, matches in enumerate(hits):
        expected = {str(int(value)) for value in truth[position][:k]}
        found = {match.key for match in matches[:k]}
        recalls.append(len(expected & found) / max(len(expected), 1))
    batch_s = float(timing.get("batch_s", 0.0))
    return {
        "workers": workers,
        "recall_at_k": round(float(np.mean(recalls)), 6) if recalls else 0.0,
        "qps": round(len(query) / max(batch_s, 1e-9), 2),
        "batch_ms": round(batch_s * 1000.0, 4),
        "groups": int(timing.get("groups", 0)),
        "load_s": round(float(timing.get("load_s", 0.0)), 3),
    }


def _measure(db: ShardedDB, query, truth, args, workers: int, search_kwargs: dict):
    if args.warmup and len(query):
        db.search(query[0], k=args.k, search_workers=workers, **search_kwargs)
    if getattr(args, "batch_queries", False):
        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            started = time.perf_counter()
            hits = db.search_batch(
                query,
                k=args.k,
                search_workers=workers,
                batch_queries=True,
                **search_kwargs,
            )
            batch_s = time.perf_counter() - started
        finally:
            if gc_was_enabled:
                gc.enable()
        return _summary_batch(
            query, truth, hits, args.k, workers, {"batch_s": batch_s}
        )
    hits = []
    latencies = []
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        for vector in query:
            started = time.perf_counter()
            hits.append(
                db.search(vector, k=args.k, search_workers=workers, **search_kwargs)
            )
            latencies.append((time.perf_counter() - started) * 1000)
    finally:
        if gc_was_enabled:
            gc.enable()
    return _summary(query, truth, hits, latencies, args.k, workers)


def _measure_bounded(
    search: ShardedSearch, query, truth, args, workers: int, search_kwargs: dict
):
    search.search_workers = workers
    if args.warmup and len(query):
        search.search(query[0], k=args.k, **search_kwargs)
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        if getattr(args, "batch_queries", False):
            hits = search.search_batch(
                query, k=args.k, batch_queries=True, **search_kwargs
            )
        else:
            hits = search.search_batch(query, k=args.k, **search_kwargs)
    finally:
        if gc_was_enabled:
            gc.enable()
    if getattr(args, "batch_queries", False):
        return _summary_batch(
            query, truth, hits, args.k, workers, search.last_timing
        )
    return _summary(
        query,
        truth,
        hits,
        search.last_total_query_ms,
        args.k,
        workers,
        load_s=search.last_timing.get("load_s", 0.0),
    )


def run(args) -> dict:
    query, truth, corpus = _queries_and_truth(args)
    if not Path(args.root).is_dir():
        raise SystemExit(f"shard root does not exist: {args.root}")
    started = time.perf_counter()
    resident_shards = getattr(args, "resident_shards", None)
    resident_cache = bool(getattr(args, "resident_cache", False))
    if resident_cache and resident_shards is None:
        raise SystemExit("--resident-cache requires --resident-shards")
    if resident_shards is not None:
        search = ShardedSearch(
            args.root,
            load_vectors=not args.index_only,
            resident_shards=resident_shards,
            search_workers=1,
            verify_checksums=not getattr(args, "no_verify_checksums", False),
            resident_cache=resident_cache,
        )
        db = None
        load_s = round(time.perf_counter() - started, 3)
        index = search.storage.get("index", "flat")
    else:
        db = ShardedDB(
            args.root,
            readonly=True,
            load_vectors=not args.index_only,
            search_workers=1,
        )
        search = None
        load_s = round(time.perf_counter() - started, 3)
        index = db.shards[0].index_name
    if args.index_only and index != "graph":
        raise SystemExit("--index-only is only available for graph shards")
    max_rss = float(args.max_rss_mb or 0)
    rss = _rss_mb()
    if max_rss and rss > max_rss:
        raise SystemExit(f"memory budget exceeded after load: {rss:.0f} MB")
    search_kwargs = _search_kwargs(index, args)
    results = []
    for workers in args.workers:
        if search is not None:
            result = _measure_bounded(
                search, query, truth, args, workers, search_kwargs
            )
        else:
            result = _measure(db, query, truth, args, workers, search_kwargs)
        result["rss_mb"] = _rss_mb()
        results.append(result)
    receipt = {
        "schema": "mycelium-product-fanout@1",
        "code_version": _code_version(),
        "corpus": corpus,
        "root": str(Path(args.root)),
        "mode": (
            "bounded-batch-index-only"
            if resident_shards is not None
            and args.index_only
            and getattr(args, "batch_queries", False)
            else "bounded-batch-vectors"
            if resident_shards is not None and getattr(args, "batch_queries", False)
            else "batch-index-only"
            if args.index_only and getattr(args, "batch_queries", False)
            else "batch-vectors"
            if getattr(args, "batch_queries", False)
            else "bounded-index-only"
            if resident_shards is not None and args.index_only
            else "bounded-vectors"
            if resident_shards is not None
            else "index_only"
            if args.index_only
            else "vectors"
        ),
        "bounded": resident_shards is not None,
        "resident_shards": resident_shards,
        "resident_cache": resident_cache,
        "batch_queries": bool(getattr(args, "batch_queries", False)),
        "index": index,
        "dim": int(db.dim if db is not None else search.dim),
        "shards": int(db.spec.shards if db is not None else search.spec.shards),
        "count": int(len(db) if db is not None else len(search)),
        "k": int(args.k),
        "queries": int(len(query)),
        "load_vectors": not args.index_only,
        "load_s": None if resident_shards is not None else load_s,
        "rss_mb": rss,
        "search_kwargs": search_kwargs,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
        },
        "runtime": {
            "python": platform.python_version(),
            "native": os.environ.get("MYCELIUM_NATIVE", "auto"),
        },
        "results": results,
    }
    if db is not None:
        db.close()
    if search is not None:
        search.close()
    del db, search
    gc.collect()
    return receipt


def _workers(value: str) -> list[int]:
    try:
        workers = [int(part) for part in value.split(",") if part]
    except ValueError as error:
        raise argparse.ArgumentTypeError(
            "workers must be comma-separated integers"
        ) from error
    if not workers or any(worker < 1 for worker in workers):
        raise argparse.ArgumentTypeError("workers must be positive integers")
    return workers


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="shard directory")
    parser.add_argument(
        "--corpus",
        default="synthetic",
        help="synthetic (default) or an HDF5 corpus name with --data-dir",
    )
    parser.add_argument("--data-dir", default="", help="HDF5 corpus path")
    parser.add_argument("--count", type=int, default=20000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--batch", type=int, default=5000)
    parser.add_argument("--exact-chunk", type=int, default=50000)
    parser.add_argument(
        "--workers",
        type=_workers,
        default=[1, 2, 4, 8],
        help="comma-separated search_workers values (default: 1,2,4,8)",
    )
    parser.add_argument(
        "--ef-search",
        type=int,
        default=128,
        help="graph ef_search value (default: 128)",
    )
    parser.add_argument(
        "--nprobe", type=int, help="IVF probe count for ivf and e8ivf shards"
    )
    parser.add_argument(
        "--index-only",
        action="store_true",
        help="load graph shards with load_vectors=False; search only",
    )
    parser.add_argument(
        "--resident-shards",
        type=int,
        help="use ShardedSearch and keep this many shards decoded",
    )
    parser.add_argument(
        "--resident-cache",
        action="store_true",
        help="retain loaded ShardedSearch groups across batches (all-shard memory)",
    )
    parser.add_argument(
        "--no-verify-checksums",
        action="store_true",
        help="skip per-shard SHA-256 checks in bounded search",
    )
    parser.add_argument(
        "--batch-queries",
        action="store_true",
        help="send the whole query list to each shard's nearest_batch",
    )
    parser.add_argument(
        "--warmup", action="store_true", help="run one warmup query per worker count"
    )
    parser.add_argument(
        "--max-rss-mb",
        type=float,
        default=0,
        help="abort if RSS after load exceeds this MB budget",
    )
    parser.add_argument("--out", default="", help="write the receipt JSON to this path")
    args = parser.parse_args(argv)
    receipt = run(args)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
