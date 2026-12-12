"""Measure the forked read-only HTTP service at several worker counts.

    python -m experiments.service_cluster \
      --count 100000 --dim 64 --queries 100 --k 10 \
      --concurrency 1,2,4,8 --workers 4 --max-concurrent 16 \
      --out labs/data/s4_service_cluster.json

The harness builds a synthetic collection, closes it, starts
``mycelium serve-http --read-only --workers N`` as a subprocess, and records the
same service metrics as ``experiments.service_slo``. The workers share the
read-only arrays through copy-on-write after the parent warms the index. This is
a bounded local slice, not a 1M or 10M service claim.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from experiments.scale_run import _code_version, _cpu_name, _ram_gb
from experiments.service_contract import ContractError, validate_result
from experiments.service_slo import _post, _run_level, build_collection

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_ready(base_url: str, process: subprocess.Popen, timeout: float = 60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stderr = process.stderr.read() if process.stderr else ""
            raise RuntimeError(f"service cluster exited early: {stderr}")
        try:
            with urllib.request.urlopen(f"{base_url}/health", timeout=1.0) as response:
                return json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise RuntimeError("service cluster did not become ready")


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process.poll() is None:
        process.wait(timeout=5)


def _run_cluster_slo(
    *,
    count: int,
    dim: int,
    queries: int,
    k: int,
    concurrency: list[int],
    workers: int,
    max_concurrent: int,
    request_timeout: float | None,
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
    stats = db.stats()
    db.close()

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    command = [
        sys.executable,
        "-m",
        "mycelium",
        "serve-http",
        str(db_path),
        "--read-only",
        "--workers",
        str(workers),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--max-concurrent",
        str(max_concurrent),
        "--request-timeout",
        str(request_timeout),
        "--warm-index",
    ]
    process = subprocess.Popen(
        command,
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    failures = []
    try:
        _wait_ready(base_url, process)
        for index in range(warmup):
            result = _post(base_url, query_vectors[index % queries].tolist(), k)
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
    finally:
        _stop(process)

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
            "readonly": True,
            "max_concurrent": max_concurrent,
            "request_timeout_s": request_timeout,
            "workers": workers,
            "mode": "forked-workers",
        },
        "config": {
            "k": k,
            "queries": queries,
            "warmup": warmup,
            "concurrency": concurrency,
            "count": count,
            "dim": dim,
            "seed": seed,
            "workers": workers,
            "request_timeout_s": request_timeout,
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
            "workers are forked from one read-only parent and share arrays "
            "copy-on-write",
            "each worker uses RAYON_NUM_THREADS=max(1, cores/workers)",
            "each request opens a new HTTP connection",
            "request_timeout_s bounds socket reads/writes, not a running search",
            "warmup requests are excluded",
            "this is a bounded local service slice, not a 1M or 10M claim",
        ],
        "failures": failures,
    }
    validate_result(receipt)
    return receipt


def run_cluster_slo(
    *,
    count: int = 100_000,
    dim: int = 64,
    queries: int = 100,
    k: int = 10,
    concurrency: list[int] | None = None,
    workers: int = 2,
    max_concurrent: int = 16,
    request_timeout: float | None = 30.0,
    warmup: int = 3,
    seed: int = 7,
    db_path: Path | None = None,
) -> dict:
    levels = sorted(concurrency or [1, 2, 4, 8])
    if count < 1 or dim < 1 or queries < 1 or k < 1 or warmup < 0:
        raise ValueError("count, dim, queries, and k must be positive")
    if workers < 1:
        raise ValueError("workers must be positive")
    if max_concurrent < 1:
        raise ValueError("max_concurrent must be positive")
    if request_timeout is not None and request_timeout <= 0:
        raise ValueError("request_timeout must be positive or None")
    if not levels or any(level < 1 for level in levels):
        raise ValueError("concurrency must contain positive integers")
    if len(set(levels)) != len(levels):
        raise ValueError("concurrency must not contain duplicates")
    if db_path is None:
        with tempfile.TemporaryDirectory(prefix="mycelium-cluster-") as directory:
            return _run_cluster_slo(
                count=count,
                dim=dim,
                queries=queries,
                k=k,
                concurrency=levels,
                workers=workers,
                max_concurrent=max_concurrent,
                request_timeout=request_timeout,
                warmup=warmup,
                seed=seed,
                db_path=Path(directory) / "cluster.npz",
            )
    return _run_cluster_slo(
        count=count,
        dim=dim,
        queries=queries,
        k=k,
        concurrency=levels,
        workers=workers,
        max_concurrent=max_concurrent,
        request_timeout=request_timeout,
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
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--max-concurrent", type=int, default=16)
    parser.add_argument("--request-timeout", type=float, default=30.0)
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--db", type=Path)
    parser.add_argument(
        "--out", type=Path, default=Path("labs/data/s4_service_cluster.json")
    )
    args = parser.parse_args(argv)
    try:
        concurrency = [
            int(value) for value in args.concurrency.split(",") if value.strip()
        ]
        receipt = run_cluster_slo(
            count=args.count,
            dim=args.dim,
            queries=args.queries,
            k=args.k,
            concurrency=concurrency,
            workers=args.workers,
            max_concurrent=args.max_concurrent,
            request_timeout=args.request_timeout,
            warmup=args.warmup,
            seed=args.seed,
            db_path=args.db,
        )
    except (OSError, ValueError, ContractError) as error:
        print(f"service cluster: {error}")
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    for level in receipt["levels"]:
        print(
            f"workers={receipt['server']['workers']} "
            f"concurrency={level['concurrency']} "
            f"p50={level['p50_ms']:.2f}ms p99={level['p99_ms']:.2f}ms "
            f"qps={level['qps']:.1f} success_qps={level['success_qps']:.1f} "
            f"recall={level['recall_at_k']:.4f} errors={level['errors']}"
        )
    print(f"-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
