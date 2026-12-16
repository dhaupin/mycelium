"""Bounded concurrency and SLO check for the JSON HTTP search endpoint.

This is the S4 query-service slice: it measures the service, not just the store. It
starts the real ``HttpApiServer`` on a read-only database, sends concurrent
search requests, and records p50/p95/p99, QPS, and typed errors. It is not a
production SLO claim; the host, corpus, and concurrency are always recorded.
"""

from __future__ import annotations

import argparse
import gc
import json
import math
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from mycelium import __version__
from mycelium.db import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium.store import native

SCHEMA = "mycelium-query-slo@1"
DEFAULT_COLLECTION = "documents"


def percentile(values, fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def latency_summary(values) -> dict:
    values = [float(value) for value in values]
    if not values:
        return {"count": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0, "max": 0.0}
    return {
        "count": len(values),
        "p50": round(percentile(values, 0.50), 3),
        "p95": round(percentile(values, 0.95), 3),
        "p99": round(percentile(values, 0.99), 3),
        "max": round(max(values), 3),
    }


def load_queries(args) -> tuple[list[list[float]], str]:
    if args.data_dir:
        try:
            import h5py
        except ImportError as error:
            raise SystemExit("--data-dir requires h5py") from error
        with h5py.File(args.data_dir, "r") as handle:
            if "test" not in handle:
                raise SystemExit(f"{args.data_dir} has no test dataset")
            test = np.asarray(handle["test"][: args.queries], dtype=float)
        if test.ndim != 2:
            raise SystemExit("test dataset must be two-dimensional")
        return test.tolist(), args.corpus
    rng = np.random.default_rng(args.seed)
    return rng.normal(size=(args.queries, args.dim)).tolist(), "synthetic"


def _search(port: int, collection: str, vector, k: int, token: str | None, timeout: float):
    body = json.dumps({"vector": vector, "k": k}).encode("utf-8")
    headers = {"Content-Type": "application/json", "Connection": "close"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/collections/{collection}/search",
        data=body,
        headers=headers,
        method="POST",
    )
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read())
            return {
                "ok": True,
                "status": response.status,
                "latency_ms": (time.perf_counter() - started) * 1000.0,
                "matches": len(payload.get("matches", [])),
            }
    except urllib.error.HTTPError as error:
        return {
            "ok": False,
            "status": error.code,
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "error": f"HTTP {error.code}",
        }
    except Exception as error:
        return {
            "ok": False,
            "status": 0,
            "latency_ms": (time.perf_counter() - started) * 1000.0,
            "error": f"{type(error).__name__}: {error}",
        }


def run_load(
    *,
    port: int,
    collection: str,
    queries: list[list[float]],
    requests: int,
    concurrency: int,
    k: int = 10,
    warmup: int = 0,
    token: str | None = None,
    timeout: float = 30.0,
) -> dict:
    if requests <= 0:
        raise ValueError("requests must be positive")
    if concurrency <= 0:
        raise ValueError("concurrency must be positive")
    if not queries:
        raise ValueError("at least one query is required")

    def one(index: int) -> dict:
        return _search(
            port,
            collection,
            queries[index % len(queries)],
            k,
            token,
            timeout,
        )

    for index in range(min(warmup, requests)):
        one(index)
    gc.collect()
    gc.freeze()

    per_worker = [requests // concurrency] * concurrency
    for index in range(requests % concurrency):
        per_worker[index] += 1
    barrier = threading.Barrier(concurrency + 1)
    results: list[dict] = []
    lock = threading.Lock()

    def worker(worker_id: int) -> None:
        barrier.wait()
        local = []
        for offset in range(per_worker[worker_id]):
            local.append(one(worker_id + offset * concurrency))
        with lock:
            results.extend(local)

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(worker, worker_id) for worker_id in range(concurrency)]
        barrier.wait()
        for future in futures:
            future.result()
    elapsed = time.perf_counter() - started

    successes = [result["latency_ms"] for result in results if result["ok"]]
    errors = [result for result in results if not result["ok"]]
    by_status: dict[str, int] = {}
    by_error: dict[str, int] = {}
    for result in errors:
        by_status[str(result["status"])] = by_status.get(str(result["status"]), 0) + 1
        message = result.get("error", "unknown")
        by_error[message] = by_error.get(message, 0) + 1
    return {
        "requests": len(results),
        "concurrency": concurrency,
        "elapsed_s": round(elapsed, 6),
        "qps": round(len(results) / elapsed, 3) if elapsed else 0.0,
        "latency_ms": latency_summary(successes),
        "errors": {
            "count": len(errors),
            "rate": round(len(errors) / len(results), 6) if results else 0.0,
            "by_status": by_status,
            "by_error": by_error,
        },
        "matches": sorted({result.get("matches", 0) for result in results if result["ok"]}),
    }


def evaluate_budget(result: dict, budget: dict | None) -> tuple[bool, list[str]]:
    if not budget:
        return True, []
    failures = []
    p99 = result["latency_ms"]["p99"]
    if budget.get("p99_ms") is not None and p99 > float(budget["p99_ms"]):
        failures.append(f"p99 {p99} > {budget['p99_ms']}")
    if budget.get("min_qps") is not None and result["qps"] < float(budget["min_qps"]):
        failures.append(f"qps {result['qps']} < {budget['min_qps']}")
    if (
        budget.get("max_error_rate") is not None
        and result["errors"]["rate"] > float(budget["max_error_rate"])
    ):
        failures.append(
            f"error_rate {result['errors']['rate']} > {budget['max_error_rate']}"
        )
    return not failures, failures


def run(args) -> dict:
    native.configure_threads(getattr(args, "rayon_threads", None))
    queries, corpus = load_queries(args)
    metadata = MyceliumDB(args.path, readonly=True)
    if len(queries[0]) != metadata.dim:
        metadata.close()
        raise ValueError(
            f"query dimension {len(queries[0])} does not match database {metadata.dim}"
        )
    count = len(metadata)
    dim = metadata.dim
    index_name = metadata.store.index_name
    index = getattr(metadata.store, "_index", None)
    nprobe = getattr(index, "nprobe", None)
    candidates = getattr(index, "candidates", None)
    metadata.close()
    if args.candidates is not None:
        candidates = args.candidates

    workers = int(getattr(args, "workers", 1) or 1)
    server = None
    cluster = None
    try:
        if workers > 1:
            from mycelium_ext.connectors.http_replicas import HttpReplicaCluster

            cluster = HttpReplicaCluster(
                args.path,
                workers=workers,
                host=args.host,
                port=args.port,
                max_concurrent=args.max_concurrent,
                request_timeout=args.request_timeout,
                nprobe=args.nprobe,
                candidates=args.candidates,
                rayon_threads=args.rayon_threads,
                warm_index=True,
                preload=getattr(args, "preload", True),
            )
            cluster.start()
            port = cluster.port
        else:
            db = MyceliumDB(args.path, readonly=True)
            if args.nprobe is not None or args.candidates is not None:
                db.store._ensure_index()
                if args.nprobe is not None:
                    db.store._index.nprobe = args.nprobe
                if args.candidates is not None:
                    db.store._index.candidates = args.candidates
            server = HttpApiServer(
                db,
                host=args.host,
                port=args.port,
                max_concurrent=args.max_concurrent,
                request_timeout=args.request_timeout,
            )
            server.start()
            port = server.port
        result = run_load(
            port=port,
            collection=args.collection,
            queries=queries,
            requests=args.requests,
            concurrency=args.concurrency,
            k=args.k,
            warmup=args.warmup,
            token=args.token,
            timeout=args.timeout,
        )
        budget = json.loads(Path(args.budget).read_text()) if args.budget else None
        passed, failures = evaluate_budget(result, budget)
        receipt = {
            "schema": SCHEMA,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "mycelium_version": __version__,
            "corpus": corpus,
            "count": count,
            "dim": dim,
            "index": index_name,
            "nprobe": args.nprobe if args.nprobe is not None else nprobe,
            "candidates": candidates,
            "native_threads": args.rayon_threads,
            "k": args.k,
            "warmup": args.warmup,
            "server": {
                "host": args.host,
                "threading": "ThreadingHTTPServer",
                "workers": workers,
                "preload": bool(getattr(args, "preload", True)),
                "concurrent_reads": True,
                "search_lock": False,
            },
            **result,
            "budget": budget,
            "passed": passed,
            "failures": failures,
        }
    finally:
        if server is not None:
            server.stop()
            db.close()
        if cluster is not None:
            cluster.stop()
    if args.out:
        Path(args.out).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", required=True, help="existing MyceliumDB path")
    parser.add_argument("--collection", default=DEFAULT_COLLECTION)
    parser.add_argument("--data-dir", help="HDF5 corpus with a test dataset")
    parser.add_argument("--corpus", default="sift1m")
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--dim", type=int, default=128)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--requests", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--nprobe", type=int)
    parser.add_argument("--candidates", type=int)
    parser.add_argument("--rayon-threads", type=int)
    parser.add_argument(
        "--preload",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="share one preloaded snapshot across replica workers",
    )
    parser.add_argument("--max-concurrent", type=int)
    parser.add_argument("--request-timeout", type=float)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--warmup", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token")
    parser.add_argument("--budget", help="JSON with p99_ms, min_qps, max_error_rate")
    parser.add_argument("--out", help="write the receipt JSON here")
    args = parser.parse_args(argv)
    try:
        receipt = run(args)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"query_slo: {error}")
        return 2
    print(
        f"{receipt['corpus']} count={receipt['count']} index={receipt['index']} "
        f"concurrency={receipt['concurrency']} p50={receipt['latency_ms']['p50']}ms "
        f"p95={receipt['latency_ms']['p95']}ms p99={receipt['latency_ms']['p99']}ms "
        f"qps={receipt['qps']} errors={receipt['errors']['count']} "
        f"passed={receipt['passed']}"
    )
    return 0 if receipt["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
