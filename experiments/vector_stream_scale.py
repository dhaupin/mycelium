"""Streaming vector-sharded build and bounded-fanout receipt.

This is the 10M-shaped companion to ``stream_scale.py``. It trains a vector
routing spec on a bounded sample, writes the corpus in blocks, and builds one
``VectorShardedDB``. Queries probe only the routed shards. ``--nprobe`` and
``--nprobe-sweep`` control routing between shards; ``--index-nprobe`` sets the
IVF probe count inside each routed shard.

The receipt uses ``mycelium-scale-run@1`` so the existing scale contract, cost
model, and gate can read it. It builds synthetic/clustered corpora or an HDF5
corpus named by ``--corpus`` and ``--data-dir``.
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
    _file_sha256,
    _ram_gb,
    _rss_mb,
)
from experiments.scale_contract import validate_result
from experiments.stream_scale import (
    _hdf5_chunks,
    _hdf5_query,
    _preflight_hdf5,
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
    index_nprobe: int | None,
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
    if index_nprobe is not None:
        options["nprobe"] = index_nprobe
    elif nprobe is not None:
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


def _search(
    db,
    query,
    truth,
    *,
    k: int,
    nprobe: int | None,
    index_nprobe: int | None,
):
    latencies = []
    recalls = []
    for position, vector in enumerate(query):
        started = time.perf_counter()
        hits = db.search(
            vector,
            k=k,
            nprobe=nprobe,
            index_nprobe=index_nprobe,
        )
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
    corpus_sha = None
    subset = False
    index_nprobe = getattr(args, "index_nprobe", None)
    if args.corpus in {"sift1m", "sift10m", "deep10m"}:
        if not args.data_dir:
            raise SystemExit("--data-dir is required for an HDF5 corpus")
        data_path = Path(args.data_dir)
        full, hdf5_dim, count = _preflight_hdf5(
            data_path, args.count, args.queries, args.k
        )
        dim = hdf5_dim
        factory = lambda: _hdf5_chunks(data_path, count, args.batch)
        query, neighbors = _hdf5_query(data_path, args.queries, args.k, count)
        truth_started = time.perf_counter()
        truth = (
            exact_top_k_stream(factory, query, args.k, args.exact_chunk)
            if neighbors is None
            else neighbors
        )
        truth_s = round(time.perf_counter() - truth_started, 3)
        corpus_name = args.corpus if count == full else f"{args.corpus}-subset"
        corpus_sha = getattr(args, "corpus_sha256", None) or _file_sha256(data_path)
        subset = count != full
    elif args.corpus == "clustered":
        factory = lambda: _clustered_chunks(count, dim, args.batch, args.seed)
        query = _clustered_block(
            args.seed,
            count + 1,
            count + 1 + args.queries,
            dim,
        )
        corpus_name = "synthetic-clustered"
        truth_started = time.perf_counter()
        truth = exact_top_k_stream(factory, query, args.k, args.exact_chunk)
        truth_s = round(time.perf_counter() - truth_started, 3)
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
        index_nprobe=index_nprobe,
        nlist=args.nlist,
        candidates=args.candidates,
        batch=args.batch,
        max_rss_mb=args.max_rss_mb,
        warm=bool(args.warm_index),
    )
    try:
        sweep = getattr(args, "nprobe_sweep", None)
        route_probes = (
            [int(value) for value in sweep.split(",") if value.strip()]
            if sweep
            else [args.nprobe]
        )
        sweeps = []
        for route_probe in route_probes:
            item = _search(
                db,
                query,
                truth,
                k=args.k,
                nprobe=route_probe,
                index_nprobe=index_nprobe,
            )
            item["nprobe"] = route_probe
            item["index_nprobe"] = index_nprobe
            sweeps.append(item)
        metrics = sweeps[0]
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
                nprobe=route_probes[0],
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
            "nprobe": route_probes[0],
            "index_nprobe": index_nprobe,
            "distribution": distribution,
        }
    )
    corpus = {
        "name": corpus_name,
        "dim": dim,
        "count": count,
        "synthetic": corpus_sha is None,
    }
    if corpus_sha is None:
        corpus["seed"] = int(args.seed)
    else:
        corpus["sha256"] = corpus_sha
    if subset:
        corpus["subset"] = True
    result = {
        "schema": SCHEMA,
        "code_version": _code_version(),
        "corpus": corpus,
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
        "sweeps": sweeps,
        "config": {
            "stream": True,
            "shard_by": "vector",
            "shards": int(args.shards),
            "train_sample": int(args.train_sample),
            "train_iterations": int(args.train_iterations),
            "batch": int(args.batch),
            "k": int(args.k),
            "queries": int(args.queries),
            "nprobe": route_probes[0],
            "nprobe_sweep": route_probes,
            "index_nprobe": index_nprobe,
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
        choices=("synthetic", "clustered", "sift1m", "sift10m", "deep10m"),
    )
    parser.add_argument("--data-dir", type=Path, help="HDF5 corpus path")
    parser.add_argument("--corpus-sha256")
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
    parser.add_argument(
        "--nprobe", type=int, help="routing probe count (default: all shards)"
    )
    parser.add_argument("--nprobe-sweep", help="comma-separated routing probe counts")
    parser.add_argument(
        "--index-nprobe",
        type=int,
        help="per-shard IVF probe count (default: reuse the build probe count)",
    )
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
