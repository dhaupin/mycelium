"""Streaming vector-sharded build and bounded-fanout receipt.

This is the 10M-shaped companion to ``stream_scale.py``. It trains a vector
routing spec on a bounded sample, writes the corpus in blocks, and builds one
``MyceliumKV`` shard at a time. Queries probe only the routed shards.

The receipt uses ``mycelium-scale-run@1`` so the existing scale contract, cost
model, and gate can read it. It is a local synthetic receipt unless a caller
adds a real corpus loader.
"""

from __future__ import annotations

import argparse
import gc
import json
import platform
import shutil
import sys
import time
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _ram_gb,
    _rss_mb,
)
from experiments.scale_contract import validate_result
from experiments.stream_scale import (
    _synthetic_block,
    _synthetic_chunks,
    exact_top_k_stream,
)
from mycelium.vector_shard import (
    VectorShardedDB,
    VectorShardedRemote,
    train_vector_shards,
)

SCHEMA = "mycelium-scale-run@1"
CLUSTERS = 128


def _clustered_centers(dim: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng([seed, 0xC1])
    return rng.normal(size=(CLUSTERS, dim)).astype(np.float32) * 3.0


def _clustered_block(seed: int, start: int, stop: int, dim: int) -> np.ndarray:
    centers = _clustered_centers(dim, seed)
    parts = []
    for block_start in range(start, stop, 4096):
        count = min(4096, stop - block_start)
        rng = np.random.default_rng([seed, block_start])
        ids = rng.integers(0, CLUSTERS, size=count)
        noise = rng.normal(size=(count, dim)).astype(np.float32) * 0.15
        parts.append(centers[ids] + noise)
    if not parts:
        return np.empty((0, dim), dtype=np.float32)
    return np.concatenate(parts, axis=0)


def _clustered_chunks(count: int, dim: int, batch: int, seed: int):
    for start in range(0, count, batch):
        stop = min(start + batch, count)
        yield start, _clustered_block(seed, start, stop, dim)


def _sample(factory, sample: int) -> np.ndarray:
    parts = []
    taken = 0
    for _, block in factory():
        if taken >= sample:
            break
        take = min(sample - taken, len(block))
        parts.append(block[:take])
        taken += take
    if not parts:
        raise ValueError("sample must select at least one vector")
    return np.concatenate(parts, axis=0)


def _build(
    root: Path,
    spec,
    factory,
    *,
    index: str,
    compact: bool,
    nprobe: int | None,
    nlist: int | None,
    candidates: int | None,
    batch: int,
    max_rss_mb: float,
    warm: bool,
):
    root = Path(root)
    if root.exists():
        shutil.rmtree(root)
    options = {"compact": compact, "fsync": False, "auto_flush": False}
    if nprobe is not None:
        options["nprobe"] = nprobe
    if nlist is not None:
        options["nlist"] = nlist
    if candidates is not None:
        options["candidates"] = candidates
    db = VectorShardedDB(root, spec, index=index, **options)
    started = time.perf_counter()
    warm_s = 0.0
    try:
        for start, block in factory():
            if max_rss_mb and _rss_mb() > max_rss_mb:
                raise RuntimeError(
                    f"memory budget exceeded during build: {_rss_mb():.0f} MB "
                    f"> {max_rss_mb:.0f} MB"
                )
            block = np.asarray(block, dtype=np.float32)
            keys = [str(start + offset) for offset in range(len(block))]
            db.put_many(keys, block)
        db.flush()
        if warm:
            for shard in db.shards:
                shard._ensure_index()
                index_object = shard._index
                warm_method = getattr(index_object, "warm", None)
                if warm_method is not None:
                    warm_method()
                shard.flush()
            warm_s = time.perf_counter() - started
        return db, round(time.perf_counter() - started, 3), round(warm_s, 3)
    except Exception:
        db.close()
        raise


def _search(db, query, truth, *, k: int, nprobe: int | None):
    latencies = []
    recalls = []
    for position, vector in enumerate(query):
        started = time.perf_counter()
        hits = db.search(vector, k=k, nprobe=nprobe)
        latencies.append((time.perf_counter() - started) * 1000.0)
        expected = {str(int(value)) for value in truth[position][:k]}
        actual = {hit.key for hit in hits[:k]}
        recalls.append(len(expected.intersection(actual)) / max(1, len(expected)))
    ordered = np.sort(np.asarray(latencies, dtype=float))
    return {
        "recall_at_10": round(float(np.mean(recalls)), 6) if recalls else 0.0,
        "qps": round(len(query) / max(sum(latencies) / 1000.0, 1e-9), 2),
        "p50_ms": round(float(np.percentile(ordered, 50)), 4) if len(ordered) else 0.0,
        "p95_ms": round(float(np.percentile(ordered, 95)), 4) if len(ordered) else 0.0,
        "p99_ms": round(float(np.percentile(ordered, 99)), 4) if len(ordered) else 0.0,
        "max_ms": round(float(ordered[-1]), 4) if len(ordered) else 0.0,
    }


def _remote_bytes(
    directory: Path,
    query,
    *,
    k: int,
    nprobe: int | None,
) -> tuple[float, float]:
    remote = VectorShardedRemote.open(directory)
    if not len(query):
        return 0.0, 0.0
    remote.search(query[0], k=k, nprobe=nprobe)
    cold = float(remote.last_search["bytes_read"])
    warm = 0.0
    if len(query) > 1:
        remote.search(query[1], k=k, nprobe=nprobe)
        warm = float(remote.last_search["bytes_read"])
    return round(cold, 1), round(warm, 1)


def run(args) -> dict:
    dim = int(args.dim)
    count = int(args.count)
    root = Path(args.root)
    portable = Path(args.portable) if args.portable else root.with_name(root.name + "-portable")
    if portable.exists():
        shutil.rmtree(portable)
    if args.corpus == "clustered":
        factory = lambda: _clustered_chunks(count, dim, args.batch, args.seed)
        query = _clustered_block(
            args.seed,
            count + 1,
            count + 1 + args.queries,
            dim,
        )
        corpus_name = "synthetic-clustered"
    else:
        factory = lambda: _synthetic_chunks(count, dim, args.batch, args.seed)
        query = _synthetic_block(args.seed + 1, 0, args.queries, dim)
        corpus_name = "synthetic-gaussian"
    truth_started = time.perf_counter()
    truth = exact_top_k_stream(factory, query, args.k, args.exact_chunk)
    truth_s = round(time.perf_counter() - truth_started, 3)

    sample = _sample(factory, args.train_sample)
    spec = train_vector_shards(
        sample,
        args.shards,
        dim=dim,
        seed=args.seed,
        iterations=args.train_iterations,
    )
    db, build_s, warm_s = _build(
        root,
        spec,
        factory,
        index=args.index,
        compact=bool(args.compact),
        nprobe=args.nprobe,
        nlist=args.nlist,
        candidates=args.candidates,
        batch=args.batch,
        max_rss_mb=args.max_rss_mb,
        warm=bool(args.warm_index),
    )
    try:
        metrics = _search(db, query, truth, k=args.k, nprobe=args.nprobe)
        portable_manifest = None
        portable_bytes = 0
        if args.compact:
            portable_manifest = db.export_portable(portable, format="mycs4")
            portable_bytes = sum(
                path.stat().st_size for path in portable.glob("shard-*.mycs4")
            )
        remote_bytes = 0.0
        remote_warm_bytes = 0.0
        if portable_manifest is not None:
            remote_bytes, remote_warm_bytes = _remote_bytes(
                portable,
                query,
                k=args.k,
                nprobe=args.nprobe,
            )
        distribution = [len(shard) for shard in db.shards]
        rss_mb = _rss_mb()
        build_total = build_s
    finally:
        db.close()

    metrics.update(
        {
            "rss_mb": rss_mb,
            "build_s": build_total,
            "index_bytes": int(portable_bytes),
            "bytes_per_query": remote_bytes,
            "warm_bytes_per_query": remote_warm_bytes,
            "bytes_basis": "remote_first_query" if remote_bytes else "portable_estimate",
            "truth_s": truth_s,
            "index_warm_s": warm_s,
            "count": count,
            "shards": int(args.shards),
            "nprobe": args.nprobe,
            "distribution": distribution,
        }
    )
    result = {
        "schema": SCHEMA,
        "code_version": _code_version(),
        "corpus": {
            "name": corpus_name,
            "dim": dim,
            "count": count,
            "synthetic": True,
            "seed": int(args.seed),
        },
        "lane": f"{args.index}.vector-shard.{args.shards}",
        "index": args.index,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": __import__("os").cpu_count() or 1,
            "ram_gb": _ram_gb(),
        },
        "runtime": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "metrics": metrics,
        "config": {
            "stream": True,
            "shard_by": "vector",
            "shards": int(args.shards),
            "train_sample": int(args.train_sample),
            "train_iterations": int(args.train_iterations),
            "batch": int(args.batch),
            "k": int(args.k),
            "queries": int(args.queries),
            "nprobe": args.nprobe,
            "nlist": args.nlist,
            "candidates": args.candidates,
            "compact": bool(args.compact),
            "warm_index": bool(args.warm_index),
            "exact_chunk": int(args.exact_chunk),
            "portable": str(portable),
        },
        "failures": [],
    }
    validate_result(result)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--corpus",
        default="clustered",
        choices=("synthetic", "clustered"),
    )
    parser.add_argument("--count", type=int, default=1_000_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--shards", type=int, default=8)
    parser.add_argument("--train-sample", type=int, default=50_000)
    parser.add_argument("--train-iterations", type=int, default=10)
    parser.add_argument("--batch", type=int, default=10_000)
    parser.add_argument("--index", default="e8ivf", choices=("flat", "ivf", "e8ivf", "auto"))
    parser.add_argument("--nprobe", type=int)
    parser.add_argument("--nlist", type=int)
    parser.add_argument("--candidates", type=int)
    parser.add_argument("--compact", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--warm-index", action="store_true")
    parser.add_argument("--max-rss-mb", type=float, default=0.0)
    parser.add_argument("--exact-chunk", type=int, default=50_000)
    parser.add_argument("--root", type=Path, default=Path("/tmp/mycelium-vector-stream"))
    parser.add_argument("--portable", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    result = run(args)
    metrics = result["metrics"]
    print(
        f"{result['corpus']['name']} {result['lane']} "
        f"recall@10={metrics['recall_at_10']} p50={metrics['p50_ms']}ms "
        f"p99={metrics['p99_ms']}ms qps={metrics['qps']} "
        f"bytes/q={metrics['bytes_per_query']} -> {args.out or 'stdout'}"
    )
    if args.out is None:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
