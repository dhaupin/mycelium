"""Measure vector-routed MYCS4 fanout: recall and bytes read per query."""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path

import numpy as np

from experiments.scale_run import exact_top_k
from mycelium.vector_shard import VectorShardedDB, VectorShardedRemote


def run(
    count: int = 2000,
    dim: int = 64,
    queries: int = 100,
    shards: int = 4,
    seed: int = 11,
    nprobe_values=(1, 2, 4),
    root: str = "labs/data/vector-fanout",
    out: str = "labs/data/vector_fanout_receipt.json",
) -> dict:
    root_path = Path(root)
    output = Path(out)
    if root_path.exists():
        shutil.rmtree(root_path)
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    query = rng.normal(size=(queries, dim)).astype(np.float32)
    records = [
        (f"k{index:05d}", vectors[index], {"i": index}) for index in range(count)
    ]
    database = VectorShardedDB.create(
        root_path / "db",
        records,
        shards,
        dim=dim,
        seed=seed,
        index="flat",
        compact=True,
        fsync=False,
    )
    portable = root_path / "portable"
    database.export_portable(portable, format="mycs4")
    remote = VectorShardedRemote.open(portable)
    open_bytes = sum(
        snapshot.source.stats().bytes_read for snapshot in remote.snapshots
    )
    open_stats = remote.stats()
    truth = exact_top_k(vectors, query, 10, chunk=500)

    results = []
    for nprobe in nprobe_values:
        latencies = []
        recalls = []
        read_bytes = []
        for position, vector in enumerate(query):
            remote.clear_cache()
            started = time.perf_counter()
            found = remote.search(vector, k=10, nprobe=nprobe)
            latencies.append((time.perf_counter() - started) * 1000)
            expected = {f"k{int(value):05d}" for value in truth[position][:10]}
            actual = {match.key for match in found}
            recalls.append(len(expected.intersection(actual)) / max(1, len(expected)))
            read_bytes.append(remote.last_search["bytes_read"])
        ordered = np.sort(np.asarray(latencies, dtype=float))
        results.append(
            {
                "nprobe": int(nprobe),
                "recall_at_10": round(float(np.mean(recalls)), 6),
                "p50_ms": round(float(np.percentile(ordered, 50)), 4),
                "p95_ms": round(float(np.percentile(ordered, 95)), 4),
                "p99_ms": round(float(np.percentile(ordered, 99)), 4),
                "bytes_per_query": round(float(np.mean(read_bytes)), 2),
                "bytes_fraction": round(
                    float(np.mean(read_bytes)) / max(open_stats["total_bytes"], 1), 6
                ),
                "shards_contacted": len(remote.last_search["shards"]),
            }
        )
    database.close()
    receipt = {
        "schema": "mycelium-vector-fanout@1",
        "count": count,
        "dim": dim,
        "queries": queries,
        "shards": shards,
        "seed": seed,
        "total_bytes": open_stats["total_bytes"],
        "open_bytes": open_bytes,
        "results": results,
        "notes": [
            "nprobe=4 reads every shard's code section; keys and payloads are "
            "fetched only for each shard's local top-k.",
            "bytes_fraction excludes the one-time header/manifest reads at open.",
            "Each query is measured cold: the decoded shard cache is cleared first.",
            "This is a local file range read; the HTTP path uses the same reader.",
        ],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=2000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--shards", type=int, default=4)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--nprobe", type=int, action="append")
    parser.add_argument("--root", default="labs/data/vector-fanout")
    parser.add_argument("--out", default="labs/data/vector_fanout_receipt.json")
    args = parser.parse_args()
    values = tuple(args.nprobe) if args.nprobe else (1, 2, 4)
    receipt = run(
        count=args.count,
        dim=args.dim,
        queries=args.queries,
        shards=args.shards,
        seed=args.seed,
        nprobe_values=values,
        root=args.root,
        out=args.out,
    )
    print(
        f"{receipt['count']} vectors, {receipt['total_bytes']} bytes: "
        + ", ".join(
            f"nprobe={item['nprobe']} recall={item['recall_at_10']:.4f} "
            f"bytes={item['bytes_fraction']:.3f}"
            for item in receipt["results"]
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
