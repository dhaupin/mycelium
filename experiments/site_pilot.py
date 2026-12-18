"""Bounded S7 site/operations pre-pilot.

This is a local pre-pilot, not the durable-host S7 gate. It builds a site
database, runs local reads/writes/searches, simulates a writer crash, starts a
read-only HTTP replica, and verifies backup/restore. The receipt is
``mycelium-site-pilot@1``.

    python -m experiments.site_pilot --root /tmp/mycelium-site-pilot \
        --count 100000 --dim 128 --queries 100 --offline-seconds 10 \
        --out labs/data/site_pilot_pre_t247.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from experiments.rss import current_rss_mb, peak_rss_mb  # noqa: E402
from mycelium import MyceliumDB  # noqa: E402

DIM = 128
K = 10


def _commit() -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=ROOT, text=True
            ).strip()
        )
        return sha, dirty
    except (OSError, subprocess.CalledProcessError):
        return "unknown", False


def _host() -> dict:
    cores = os.cpu_count() or 1
    ram_gb = 0.0
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                ram_gb = round(int(line.split()[1]) / (1024 * 1024), 1)
                break
    except OSError:
        pass
    usage = shutil.disk_usage(ROOT)
    return {
        "cores": cores,
        "ram_gb": ram_gb,
        "disk_gb": round(usage.total / (1024**3), 1),
        "disk_free_gb": round(usage.free / (1024**3), 1),
    }


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 3)


def _build_database(
    path: Path, count: int, dim: int, batch: int = 1000, seed: int = 20261218
) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    db = MyceliumDB(path, dim=dim, compact=True, index="flat", auto_flush=False)
    started = time.perf_counter()
    try:
        for start in range(0, count, batch):
            stop = min(count, start + batch)
            keys = [f"site-{index:07d}" for index in range(start, stop)]
            vectors = rng.normal(size=(stop - start, dim)).astype(np.float32)
            payloads = [{"i": index} for index in range(start, stop)]
            db.put_many(keys, vectors, payloads)
        db.flush()
        report = db.verify()
        assert report["ok"] is True, report
        stats = db.stats()
    finally:
        db.close()
    return {
        "build_s": round(time.perf_counter() - started, 3),
        "count": count,
        "dim": dim,
        "verify_ok": True,
        "snapshot_bytes": path.stat().st_size,
        "wal": stats.get("wal"),
    }


def _search_metrics(path: Path, count: int, dim: int, queries: int, k: int) -> dict:
    rng = np.random.default_rng(7)
    query_vectors = rng.normal(size=(queries, dim)).astype(np.float32)
    db = MyceliumDB(path, dim=dim, readonly=True, warm_index=True)
    try:
        if count:
            db.search(query_vectors[0], k=min(k, count))
        started = time.perf_counter()
        latencies = []
        matches = 0
        for vector in query_vectors:
            before = time.perf_counter()
            result = db.search(vector, k=min(k, count))
            latencies.append((time.perf_counter() - before) * 1000)
            matches += len(result)
        elapsed = time.perf_counter() - started
    finally:
        db.close()
    return {
        "queries": queries,
        "k": min(k, count),
        "matches": matches,
        "elapsed_s": round(elapsed, 3),
        "qps": round(queries / elapsed, 2) if elapsed else 0.0,
        "p50_ms": _percentile(latencies, 0.50),
        "p95_ms": _percentile(latencies, 0.95),
        "p99_ms": _percentile(latencies, 0.99),
        "max_ms": round(max(latencies), 3) if latencies else 0.0,
    }


def _writer_restart(path: Path, dim: int, extra: int = 8) -> dict:
    marker = path.with_name(path.name + ".ready")
    marker.unlink(missing_ok=True)
    script = f"""
import os
import time
import numpy as np
from mycelium import MyceliumDB
path = {str(path)!r}
db = MyceliumDB(path, dim={dim}, compact=True, fsync=True)
rng = np.random.default_rng(99)
for i in range({extra}):
    vector = rng.normal(size={dim}).astype(np.float32)
    db.put(f"restart-{{i}}", vector, {{"restart": i}})
open({str(marker)!r}, "w").write("ready")
time.sleep(60)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 30
        while not marker.exists():
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                raise RuntimeError(
                    f"writer exited before ready: {stdout[-500:]} {stderr[-500:]}"
                )
            if time.monotonic() > deadline:
                raise TimeoutError("writer did not become ready")
            time.sleep(0.05)
        os.kill(process.pid, 9)
    finally:
        process.wait(timeout=10)
        marker.unlink(missing_ok=True)
    db = MyceliumDB(path, dim=dim)
    try:
        count = len(db)
        report = db.verify()
        repaired = db.stats()["wal"]["repaired"]
        assert count >= extra, count
        assert report["ok"] is True, report
        db.flush()
    finally:
        db.close()
    return {
        "ok": True,
        "acknowledged_writes": extra,
        "count_after_restart": count,
        "verify_ok": True,
        "wal_repaired": repaired,
    }


def _http_json(url: str, body: dict | None = None) -> dict:
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def _replica(path: Path, dim: int, count: int, k: int) -> dict:
    try:
        from mycelium_ext.connectors.http_api_server import HttpApiServer
    except ImportError as error:
        return {"ok": False, "skipped": True, "reason": str(error)}
    db = MyceliumDB(path, dim=dim, readonly=True, warm_index=True)
    server = HttpApiServer(
        db, host="127.0.0.1", port=0, max_concurrent=8, request_timeout=5
    )
    server.start()
    try:
        base = f"http://127.0.0.1:{server.port}"
        health = _http_json(f"{base}/health")
        query = np.zeros(dim, dtype=np.float32).tolist()
        result = _http_json(
            f"{base}/v1/collections/documents/search",
            {"vector": query, "k": min(k, count)},
        )
        assert health["ok"] is True, health
        assert health["readonly"] is True, health
        assert len(result["matches"]) == min(k, count), result
        return {
            "ok": True,
            "port": server.port,
            "readonly": health["readonly"],
            "matches": len(result["matches"]),
        }
    finally:
        server.stop()
        db.close()


class _OfflineGuard:
    def __init__(self):
        self.real_connect = None

    def __enter__(self):
        self.real_connect = socket.socket.connect

        def connect(sock, address):
            host = address[0] if isinstance(address, tuple) else address
            if host not in {"127.0.0.1", "::1", "localhost"}:
                raise OSError("offline simulation blocked a WAN connection")
            return self.real_connect(sock, address)

        socket.socket.connect = connect
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.real_connect is not None:
            socket.socket.connect = self.real_connect


def _offline(path: Path, dim: int, count: int, seconds: float, k: int) -> dict:
    if seconds <= 0:
        return {"ok": True, "skipped": True, "seconds": 0.0, "mode": "not-requested"}
    operations = 0
    started = time.perf_counter()
    rng = np.random.default_rng(11)
    with _OfflineGuard():
        db = MyceliumDB(path, dim=dim, auto_flush=False)
        try:
            while time.perf_counter() - started < seconds:
                db.get(f"site-{operations % max(1, count):07d}")
                db.search(rng.normal(size=dim).astype(np.float32), k=min(k, count))
                db.put(f"offline-{operations}", rng.normal(size=dim).astype(np.float32))
                operations += 1
            db.flush()
        finally:
            db.close()
    elapsed = time.perf_counter() - started
    return {
        "ok": True,
        "skipped": False,
        "seconds": round(elapsed, 3),
        "mode": "socket-blocked",
        "operations": operations,
    }


def _backup_restore(path: Path, root: Path, dim: int) -> dict:
    backup = root / "backup.mycs"
    restored_path = root / "restored.npz"
    db = MyceliumDB(path, dim=dim)
    try:
        before = len(db)
        sample_keys = db.keys()[:5]
        backup_report = db.backup(backup)
    finally:
        db.close()
    restored = MyceliumDB.restore(backup, restored_path, overwrite=True)
    try:
        after = len(restored)
        verify_report = restored.verify()
        assert verify_report["ok"] is True, verify_report
        assert after == before, (after, before)
        assert all(restored.get(key)[0].shape == (dim,) for key in sample_keys)
    finally:
        restored.close()
    return {
        "ok": True,
        "backup_bytes": backup.stat().st_size,
        "count": after,
        "sha256": backup_report.get("sha256"),
    }


def run_pilot(
    root,
    *,
    count: int = 100000,
    dim: int = DIM,
    queries: int = 100,
    k: int = K,
    offline_seconds: float = 0.0,
    seed: int = 20261218,
) -> dict:
    if count < 1 or dim < 1 or queries < 1 or k < 1:
        raise ValueError("count, dim, queries, and k must be positive")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "site.npz"
    for stale in (path, Path(f"{path}.wal"), path.with_name(path.name + ".ready")):
        stale.unlink(missing_ok=True)
    shutil.rmtree(root / "backup.mycs", ignore_errors=True)
    shutil.rmtree(root / "restored.npz", ignore_errors=True)

    errors = []
    checks = {}
    started = time.perf_counter()
    try:
        checks["build"] = _build_database(path, count, dim, seed=seed)
    except Exception as error:  # noqa: BLE001 - record the failure
        errors.append(f"build: {type(error).__name__}: {error}")
        return _receipt(
            root, count, dim, queries, k, offline_seconds, checks, errors, started, seed
        )

    def check(name, function):
        try:
            checks[name] = function()
        except Exception as error:  # noqa: BLE001 - record the failure
            errors.append(f"{name}: {type(error).__name__}: {error}")
            checks[name] = {"ok": False, "error": f"{type(error).__name__}: {error}"}

    check("search", lambda: _search_metrics(path, count, dim, queries, k))
    check("writer_restart", lambda: _writer_restart(path, dim))
    check("offline", lambda: _offline(path, dim, count, offline_seconds, k))
    check("replica", lambda: _replica(path, dim, count, k))
    check("backup_restore", lambda: _backup_restore(path, root, dim))

    db = MyceliumDB(path, dim=dim)
    try:
        verify = db.verify()
        stats = db.stats()
    finally:
        db.close()
    checks["verify"] = {"ok": bool(verify["ok"]), "wal": stats.get("wal")}
    if not verify["ok"]:
        errors.append("verify: database verify failed")
    return _receipt(
        root, count, dim, queries, k, offline_seconds, checks, errors, started, seed
    )


def _receipt(
    root: Path,
    count: int,
    dim: int,
    queries: int,
    k: int,
    offline_seconds: float,
    checks: dict,
    errors: list[str],
    started: float,
    seed: int,
) -> dict:
    commit, dirty = _commit()
    search = checks.get("search", {})
    return {
        "format": "mycelium-site-pilot@1",
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "commit": commit,
        "dirty": dirty,
        "host": _host(),
        "corpus": {"name": "site-local", "vectors": count, "dim": dim, "seed": seed},
        "index": "flat",
        "offline_seconds": offline_seconds,
        "search": search,
        "rss_mb": current_rss_mb(),
        "peak_rss_mb": peak_rss_mb(),
        "errors": errors,
        "ok": not errors,
        "checks": checks,
        "elapsed_s": round(time.perf_counter() - started, 3),
        "root": str(root),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="/tmp/mycelium-site-pilot")
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--dim", type=int, default=DIM)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=K)
    parser.add_argument("--offline-seconds", type=float, default=0.0)
    parser.add_argument("--out", default="labs/data/site_pilot_pre_t247.json")
    args = parser.parse_args(argv)
    result = run_pilot(
        args.root,
        count=args.count,
        dim=args.dim,
        queries=args.queries,
        k=args.k,
        offline_seconds=args.offline_seconds,
    )
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"site pilot {'ok' if result['ok'] else 'FAILED'}: "
        f"{result['corpus']['vectors']} x {result['corpus']['dim']}, "
        f"{result['search'].get('qps', 0)} QPS, {len(result['errors'])} error(s)"
    )
    print(f"wrote {out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
