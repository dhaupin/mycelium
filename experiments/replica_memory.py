"""Measure shared versus per-worker read-only snapshot memory.

    python -m experiments.replica_memory --count 100000 --dim 64 --workers 4

The preloaded mode opens and warms one read-only database in the parent, then
forks workers so the arrays are shared copy-on-write. The per-worker mode opens
the snapshot separately in each worker. PSS is read from
``/proc/<pid>/smaps_rollup``; this is a Linux-local measurement, not a 1M or
durable-host claim.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from experiments.scale_run import _code_version, _cpu_name, _ram_gb
from mycelium import MyceliumDB
from mycelium_ext.connectors.http_replicas import HttpReplicaCluster


def _smaps_value(pid: int, key: str) -> float | None:
    path = Path(f"/proc/{pid}/smaps_rollup")
    try:
        for line in path.read_text().splitlines():
            if line.startswith(f"{key}:"):
                return int(line.split()[1]) / 1024.0
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    return None


def _status_value(pid: int, key: str) -> float | None:
    path = Path(f"/proc/{pid}/status")
    try:
        for line in path.read_text().splitlines():
            if line.startswith(f"{key}:"):
                return int(line.split()[1]) / 1024.0
    except (FileNotFoundError, ProcessLookupError, PermissionError):
        return None
    return None


def _build(path: Path, count: int, dim: int, seed: int) -> None:
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    db = MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put_many(
            [f"v{index:08d}" for index in range(count)],
            vectors,
            [{"bucket": index % 10} for index in range(count)],
        )
        db.flush()
    finally:
        db.close()


def _sample(cluster: HttpReplicaCluster, parent_pid: int) -> dict:
    with urllib.request.urlopen(
        f"http://127.0.0.1:{cluster.port}/health", timeout=5
    ) as response:
        if response.status != 200:
            raise RuntimeError(f"replica health returned {response.status}")
    time.sleep(0.5)
    pids = [parent_pid, *cluster.worker_pids]
    pss = {pid: _smaps_value(pid, "Pss") for pid in pids}
    rss = {pid: _status_value(pid, "VmRSS") for pid in pids}
    worker_pss = [pss[pid] for pid in cluster.worker_pids if pss[pid] is not None]
    return {
        "preload": cluster.preload,
        "preloaded": cluster.preloaded,
        "pids": pids,
        "parent_pss_mb": pss.get(parent_pid),
        "worker_pss_mb": worker_pss,
        "total_pss_mb": (
            round(sum(value for value in pss.values() if value is not None), 1)
            if any(value is not None for value in pss.values())
            else None
        ),
        "total_rss_mb": (
            round(sum(value for value in rss.values() if value is not None), 1)
            if any(value is not None for value in rss.values())
            else None
        ),
    }


def run(
    *,
    count: int = 100_000,
    dim: int = 64,
    workers: int = 4,
    seed: int = 7,
    out: Path | None = None,
) -> dict:
    if count < 1 or dim < 1:
        raise ValueError("count and dim must be positive")
    if workers < 2:
        raise ValueError("workers must be at least 2")
    with tempfile.TemporaryDirectory(prefix="mycelium-replica-memory-") as directory:
        path = Path(directory) / "replica.db"
        _build(path, count, dim, seed)
        modes = []
        for preload in (True, False):
            cluster = HttpReplicaCluster(
                path,
                workers=workers,
                port=0,
                warm_index=True,
                preload=preload,
            )
            try:
                cluster.start()
                modes.append(_sample(cluster, os.getpid()))
            finally:
                cluster.stop()
    preloaded = next(mode for mode in modes if mode["preload"])
    separate = next(mode for mode in modes if not mode["preload"])
    saved = None
    saved_pct = None
    if preloaded["total_pss_mb"] and separate["total_pss_mb"]:
        saved = round(separate["total_pss_mb"] - preloaded["total_pss_mb"], 1)
        saved_pct = round(100.0 * saved / separate["total_pss_mb"], 1)
    receipt = {
        "schema": "mycelium-replica-memory@1",
        "code_version": _code_version(),
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "corpus": {
            "name": "synthetic-gaussian",
            "count": count,
            "dim": dim,
            "seed": seed,
            "synthetic": True,
        },
        "host": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "config": {
            "workers": workers,
            "warm_index": True,
            "preload": True,
        },
        "modes": modes,
        "delta": {
            "pss_saved_mb": saved,
            "pss_saved_pct": saved_pct,
        },
    }
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("labs/data/s4_replica_memory.json"),
    )
    args = parser.parse_args(argv)
    receipt = run(
        count=args.count,
        dim=args.dim,
        workers=args.workers,
        seed=args.seed,
        out=args.out,
    )
    for mode in receipt["modes"]:
        print(
            f"preload={mode['preload']} total_pss={mode['total_pss_mb']} MB "
            f"worker_pss={mode['worker_pss_mb']}"
        )
    print(
        f"saved={receipt['delta']['pss_saved_mb']} MB "
        f"({receipt['delta']['pss_saved_pct']}%) -> {args.out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
