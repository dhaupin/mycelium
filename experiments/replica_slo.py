"""Measure read-only HTTP replicas against one single-process server.

    python -m experiments.replica_slo --count 100000 --dim 64 \
      --queries 200 --concurrency 1,2,4,8 --workers 2,4 \
      --out labs/data/s4_replicas.json

This is a local synthetic slice. It proves that replica workers add search
capacity; it is not a 1M or 10M production SLO claim.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from experiments.scale_run import _code_version, _cpu_name, _ram_gb, exact_top_k
from experiments.service_slo import _post, _run_level
from mycelium import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium_ext.connectors.http_replicas import HttpReplicaCluster


def _build(path: Path, count: int, dim: int, seed: int):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"v{index:08d}" for index in range(count)]
    db = MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put_many(keys, vectors, [{"bucket": index % 10} for index in range(count)])
        db.flush()
    finally:
        db.close()
    return vectors, keys


def _warm(api, queries, k: int, count: int) -> list[dict]:
    failures = []
    for index in range(count):
        result = _post(api, queries[index % len(queries)].tolist(), k)
        if result["status"] != 200:
            failures.append({"status": result["status"]})
    return failures


def run(
    *,
    count: int = 100_000,
    dim: int = 64,
    queries: int = 200,
    k: int = 10,
    concurrency: list[int] | None = None,
    workers: list[int] | None = None,
    warmup: int = 5,
    seed: int = 7,
) -> dict:
    levels = sorted(concurrency or [1, 2, 4, 8])
    worker_counts = sorted(workers or [2, 4])
    with tempfile.TemporaryDirectory(prefix="mycelium-replica-slo-") as directory:
        path = Path(directory) / "replica.db"
        vectors, keys = _build(path, count, dim, seed)
        rng = np.random.default_rng(seed + 1)
        query_vectors = rng.normal(size=(queries, dim)).astype(np.float32)
        truth = exact_top_k(vectors, query_vectors, k)

        db = MyceliumDB(path, readonly=True)
        server = HttpApiServer(db)
        server.start()
        try:
            failures = _warm(server, query_vectors, k, warmup)
            single = [
                _run_level(server, query_vectors, truth, keys, k, level)
                for level in levels
            ]
        finally:
            server.stop()
            db.close()

        replicas = []
        for worker_count in worker_counts:
            cluster = HttpReplicaCluster(path, workers=worker_count, port=0)
            try:
                cluster.start()
                preloaded = cluster.preloaded
                failures.extend(_warm(cluster, query_vectors, k, warmup))
                replica_levels = [
                    _run_level(cluster, query_vectors, truth, keys, k, level)
                    for level in levels
                ]
            finally:
                cluster.stop()
            replicas.append(
                {
                    "mode": "replicas",
                    "workers": worker_count,
                    "preload": cluster.preload,
                    "preloaded": preloaded,
                    "levels": replica_levels,
                }
            )

    return {
        "schema": "mycelium-replica-slo@1",
        "code_version": _code_version(),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": {
            "name": "synthetic-gaussian",
            "dim": dim,
            "count": count,
            "synthetic": True,
            "seed": seed,
        },
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
        },
        "runtime": {
            "python": platform.python_version(),
            "native": os.environ.get("MYCELIUM_NATIVE"),
        },
        "config": {
            "k": k,
            "queries": queries,
            "warmup": warmup,
            "concurrency": levels,
            "workers": worker_counts,
        },
        "modes": [{"mode": "single", "workers": 1, "levels": single}, *replicas],
        "notes": [
            "each request opens a new HTTP connection",
            "warmup requests are excluded",
            "the single mode is a read-only HttpApiServer",
            "replica workers share one read-only snapshot over SO_REUSEPORT",
        ],
        "failures": failures,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--concurrency", default="1,2,4,8")
    parser.add_argument("--workers", default="2,4")
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out")
    args = parser.parse_args(argv)
    try:
        levels = [int(value) for value in args.concurrency.split(",") if value]
        workers = [int(value) for value in args.workers.split(",") if value]
        receipt = run(
            count=args.count,
            dim=args.dim,
            queries=args.queries,
            k=args.k,
            concurrency=levels,
            workers=workers,
            warmup=args.warmup,
            seed=args.seed,
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"replica_slo: {error}")
        return 2
    if args.out:
        Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    for mode in receipt["modes"]:
        for level in mode["levels"]:
            print(
                f"{mode['mode']} workers={mode['workers']} c={level['concurrency']} "
                f"qps={level['qps']:.1f} p99={level['p99_ms']:.2f}ms "
                f"errors={level['errors']}"
            )
    return 0 if not receipt["failures"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
