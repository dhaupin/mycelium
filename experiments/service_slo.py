"""Concurrent query-service SLO harness for the JSON HTTP API.

    python -m experiments.service_slo \
      --count 100000 --dim 64 --queries 100 --k 10 \
      --concurrency 1,2,4,8 --max-concurrent 8 \
      --out labs/data/s4_service_slo.json

The harness builds a synthetic collection, starts ``HttpApiServer`` in-process,
sends a fixed query set at each concurrency level, and records recall, latency,
QPS, response bytes, status counts, and error rate. It is a bounded local slice,
not a 1M or 10M service claim.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from experiments.scale_run import (
    _code_version,
    _cpu_name,
    _ram_gb,
    exact_top_k,
)
from experiments.service_contract import ContractError, validate_result
from mycelium import HttpApiServer, MyceliumDB


def _post(base_url: str, vector, k: int, timeout: float = 60.0):
    url = f"{base_url}/v1/collections/documents/search"
    body = json.dumps({"vector": vector, "k": k}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code
    except Exception:
        raw = b""
        status = 0
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    keys = []
    if status == 200:
        try:
            payload = json.loads(raw)
            keys = [match["key"] for match in payload.get("matches", [])]
        except (ValueError, KeyError, TypeError):
            status = 0
    return {
        "status": int(status),
        "raw_len": len(raw),
        "elapsed_ms": elapsed_ms,
        "keys": keys,
    }


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    return float(np.percentile(values, percentile))


def _run_level(
    base_url: str, queries, truth, keys, k: int, concurrency: int
) -> dict:
    def one(index: int):
        query_index = index % len(queries)
        result = _post(base_url, queries[query_index].tolist(), k)
        result["query_index"] = query_index
        return result

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        results = list(pool.map(one, range(len(queries))))
    wall_s = time.perf_counter() - started

    latencies = [result["elapsed_ms"] for result in results]
    status_counts = Counter(str(result["status"]) for result in results)
    errors = sum(1 for result in results if result["status"] != 200)
    successful = len(results) - errors
    hits = 0
    for result in results:
        if result["status"] != 200:
            continue
        expected = {keys[int(index)] for index in truth[result["query_index"]]}
        hits += len(expected.intersection(result["keys"]))
    return {
        "concurrency": concurrency,
        "requests": len(results),
        "errors": errors,
        "error_rate": errors / len(results),
        "qps": len(results) / wall_s if wall_s > 0 else 0.0,
        "success_qps": successful / wall_s if wall_s > 0 else 0.0,
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "p99_ms": _percentile(latencies, 99),
        "max_ms": max(latencies) if latencies else 0.0,
        "recall_at_k": hits / (len(results) * k),
        "bytes_per_query": sum(result["raw_len"] for result in results)
        / len(results),
        "status_counts": dict(status_counts),
        "wall_s": wall_s,
    }


def build_collection(
    *,
    count: int,
    dim: int,
    queries: int,
    k: int,
    seed: int,
    db_path: Path,
):
    """Build and flush a deterministic synthetic collection for a service run."""
    if db_path.exists():
        raise SystemExit(f"service SLO db already exists: {db_path}")
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    query_vectors = rng.normal(size=(queries, dim)).astype(np.float32)
    keys = [f"v{index:08d}" for index in range(count)]
    payloads = [{"bucket": index % 10} for index in range(count)]
    truth = exact_top_k(vectors, query_vectors, k)

    db = MyceliumDB.open(
        db_path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put_many(keys, vectors, payloads)
        db.flush()
    except BaseException:
        db.close()
        raise
    return db, keys, query_vectors, truth


def _run_service_slo(
    *,
    count: int,
    dim: int,
    queries: int,
    k: int,
    concurrency: list[int],
    max_concurrent: int,
    warmup: int,
    seed: int,
    db_path: Path,
) -> dict:
    db, keys, query_vectors, truth = build_collection(
        count=count,
        dim=dim,
        queries=queries,
        k=k,
        seed=seed,
        db_path=db_path,
    )
    failures = []
    try:
        api = HttpApiServer(db, max_concurrent=max_concurrent)
        api.start()
        base_url = f"http://127.0.0.1:{api.port}"
        try:
            for index in range(warmup):
                result = _post(
                    base_url, query_vectors[index % queries].tolist(), k
                )
                if result["status"] != 200:
                    failures.append(
                        {
                            "stage": "warmup",
                            "code": str(result["status"]),
                            "error": "warmup request failed",
                        }
                    )
            levels = [
                _run_level(base_url, query_vectors, truth, keys, k, level)
                for level in concurrency
            ]
            stats = db.stats()
            readonly = db.readonly
        finally:
            api.stop()
    finally:
        db.close()

    receipt = {
        "schema": "mycelium-service-slo@1",
        "code_version": _code_version(),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": {
            "name": "synthetic-gaussian",
            "dim": dim,
            "count": count,
            "synthetic": True,
            "seed": seed,
        },
        "server": {
            "host": "127.0.0.1",
            "table": "documents",
            "index": str(stats.get("index") or "flat"),
            "readonly": readonly,
            "max_concurrent": max_concurrent,
            "workers": 1,
            "mode": "in-process",
        },
        "config": {
            "k": k,
            "queries": queries,
            "warmup": warmup,
            "concurrency": concurrency,
            "count": count,
            "dim": dim,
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
        "levels": levels,
        "notes": [
            "each request opens a new HTTP connection",
            "warmup requests are excluded",
            "the HTTP server serializes database access under a process lock",
        ],
        "failures": failures,
    }
    validate_result(receipt)
    return receipt


def run_service_slo(
    *,
    count: int = 100_000,
    dim: int = 64,
    queries: int = 100,
    k: int = 10,
    concurrency: list[int] | None = None,
    max_concurrent: int = 8,
    warmup: int = 3,
    seed: int = 7,
    db_path: Path | None = None,
) -> dict:
    levels = sorted(concurrency or [1, 2, 4, 8])
    if count < 1 or dim < 1 or queries < 1 or k < 1 or warmup < 0:
        raise ValueError("count, dim, queries, and k must be positive")
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be positive")
    if not levels or any(level < 1 for level in levels):
        raise ValueError("concurrency must contain positive integers")
    if len(set(levels)) != len(levels):
        raise ValueError("concurrency must not contain duplicates")
    if db_path is None:
        with tempfile.TemporaryDirectory(prefix="mycelium-slo-") as directory:
            return _run_service_slo(
                count=count,
                dim=dim,
                queries=queries,
                k=k,
                concurrency=levels,
                max_concurrent=max_concurrent,
                warmup=warmup,
                seed=seed,
                db_path=Path(directory) / "service.npz",
            )
    return _run_service_slo(
        count=count,
        dim=dim,
        queries=queries,
        k=k,
        concurrency=levels,
        max_concurrent=max_concurrent,
        warmup=warmup,
        seed=seed,
        db_path=Path(db_path),
    )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--concurrency", default="1,2,4,8")
    parser.add_argument("--max-concurrent", type=int, default=8)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--db", type=Path)
    parser.add_argument(
        "--out", type=Path, default=Path("labs/data/s4_service_slo.json")
    )
    args = parser.parse_args(argv)
    try:
        concurrency = [
            int(value) for value in args.concurrency.split(",") if value.strip()
        ]
        receipt = run_service_slo(
            count=args.count,
            dim=args.dim,
            queries=args.queries,
            k=args.k,
            concurrency=concurrency,
            max_concurrent=args.max_concurrent,
            warmup=args.warmup,
            seed=args.seed,
            db_path=args.db,
        )
    except (OSError, ValueError, ContractError) as error:
        print(f"service SLO: {error}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    for level in receipt["levels"]:
        print(
            f"concurrency={level['concurrency']} "
            f"p50={level['p50_ms']:.2f}ms p99={level['p99_ms']:.2f}ms "
            f"qps={level['qps']:.1f} success_qps={level['success_qps']:.1f} "
            f"recall={level['recall_at_k']:.4f} errors={level['errors']}"
        )
    print(f"-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
