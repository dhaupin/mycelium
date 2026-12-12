"""S3: four-shard fanout with a measured bytes-per-query floor.

This is a bounded slice of the 10M run. It builds a key-hash sharded database,
exports one MYCS3 per shard, and reports recall, latency, QPS, RSS, total
snapshot bytes, and the range bytes a query must read (header + manifest +
codes + checksum for every probed shard).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import struct
import time
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _ram_gb,
    _rss_mb,
    _sift,
    _synthetic,
    exact_top_k,
)
from mycelium.portable import MAGIC
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-s3-shards@1"


def _mycs3_bytes(path: Path) -> dict:
    raw = path.read_bytes()
    if not raw.startswith(MAGIC):
        raise ValueError(f"not a MYCS3 snapshot: {path}")
    offset = len(MAGIC)
    manifest_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    offset += 4 + manifest_len
    codes_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    header = offset + 4
    return {
        "file_bytes": len(raw),
        "header_bytes": header,
        "codes_bytes": codes_len,
        "range_bytes": header + codes_len + 32,
    }


def run(args) -> dict:
    started = time.perf_counter()
    if args.corpus == "synthetic":
        base, query, corpus = _synthetic(
            args.count, args.dim, args.queries, args.seed
        )
    else:
        base, query, _, corpus = _sift(Path(args.data_dir), args.queries, args.k)
        if args.count and args.count < len(base):
            base = base[: args.count]
            corpus = dict(corpus, count=int(len(base)), subset=True)

    truth_started = time.perf_counter()
    truth = exact_top_k(base, query, args.k, args.exact_chunk)
    truth_s = round(time.perf_counter() - truth_started, 3)

    root = Path(args.root)
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    options = {
        "index": args.index,
        "compact": True,
        "fsync": False,
        "auto_flush": False,
    }
    if args.nprobe is not None:
        options["nprobe"] = args.nprobe
    db = ShardedDB(root, dim=int(base.shape[1]), shards=args.shards, **options)
    build_started = time.perf_counter()
    db.put_many([str(index) for index in range(len(base))], base)
    manifest_path = db.flush()
    build_s = round(time.perf_counter() - build_started, 3)

    export_dir = root / "portable"
    export_started = time.perf_counter()
    db.export_portable(export_dir)
    export_s = round(time.perf_counter() - export_started, 3)

    shard_files = sorted(export_dir.glob("shard-*.mycs"))
    sizes = [_mycs3_bytes(path) for path in shard_files]
    top_manifest = export_dir / "manifest.json"
    manifest_bytes = top_manifest.stat().st_size if top_manifest.exists() else 0
    snapshot_total = sum(item["file_bytes"] for item in sizes) + manifest_bytes
    range_per_query = sum(item["range_bytes"] for item in sizes) + manifest_bytes

    warmup_ms = 0.0
    if len(query):
        at = time.perf_counter()
        db.search(query[0], k=args.k)
        warmup_ms = round((time.perf_counter() - at) * 1000, 3)

    latencies = []
    recalls = []
    search_started = time.perf_counter()
    for position, vector in enumerate(query[1:], start=1):
        at = time.perf_counter()
        hits = db.search(vector, k=args.k)
        latencies.append((time.perf_counter() - at) * 1000)
        expected = {str(int(value)) for value in truth[position][: args.k]}
        actual = [hit.key for hit in hits]
        recalls.append(len(expected.intersection(actual)) / max(1, len(expected)))
    search_s = time.perf_counter() - search_started

    ordered = np.sort(np.asarray(latencies, dtype=float))
    result = {
        "schema": SCHEMA,
        "code_version": _code_version(),
        "corpus": corpus,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
        },
        "runtime": {"python": platform.python_version()},
        "config": {
            "shards": args.shards,
            "index": args.index,
            "nprobe": args.nprobe,
            "k": args.k,
            "queries": len(query),
            "count": int(len(base)),
            "bounded_slice": bool(args.count and args.count < 10_000_000),
        },
        "metrics": {
            "recall_at_10": round(float(np.mean(recalls)), 6),
            "p50_ms": round(float(np.percentile(ordered, 50)), 4),
            "p95_ms": round(float(np.percentile(ordered, 95)), 4),
            "p99_ms": round(float(np.percentile(ordered, 99)), 4),
            "qps": round(len(latencies) / max(search_s, 1e-9), 2),
            "warmup_ms": warmup_ms,
            "build_s": build_s,
            "export_s": export_s,
            "truth_s": truth_s,
            "total_s": round(time.perf_counter() - started, 3),
            "rss_mb": _rss_mb(),
            "distribution": [len(shard) for shard in db.shards],
        },
        "bytes": {
            "snapshot_total": snapshot_total,
            "range_per_query": range_per_query,
            "range_fraction": round(range_per_query / max(snapshot_total, 1), 6),
            "per_shard": sizes,
            "manifest": str(manifest_path.relative_to(root)),
        },
        "notes": [
            "Every shard is probed because key-hash sharding has no vector routing.",
            "range_per_query is header + manifest + codes + checksum for every shard.",
            "MYCS3 packs keys and payloads into the manifest, so a key-hash fanout "
            "reads about the full snapshot; MYCS4 shard export is the follow-up.",
            "This is a bounded slice; the 10M run uses the same command on a host "
            "with enough RAM, or a streaming corpus loader.",
        ],
        "failures": [],
    }
    db.close()
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", choices=["synthetic", "sift1m"], default="synthetic")
    parser.add_argument("--data-dir", default="/workspace/data/sift-128-euclidean.hdf5")
    parser.add_argument("--count", type=int, default=200000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument("--index", default="e8ivf", choices=["flat", "ivf", "e8ivf"])
    parser.add_argument("--nprobe", type=int)
    parser.add_argument("--exact-chunk", type=int, default=50000)
    parser.add_argument("--root", default="labs/data/s3-shards")
    parser.add_argument("--out", default="labs/data/s3_shards.json")
    args = parser.parse_args(argv)
    result = run(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    metrics = result["metrics"]
    print(
        f"{result['corpus']['name']} {result['config']['count']} vectors "
        f"{result['config']['shards']} shards recall@10={metrics['recall_at_10']:.4f} "
        f"p50={metrics['p50_ms']:.2f}ms qps={metrics['qps']:.1f} "
        f"range={result['bytes']['range_per_query'] / 1e6:.1f}MB -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
