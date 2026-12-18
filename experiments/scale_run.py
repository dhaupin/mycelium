"""Run one reproducible scale measurement under the S0 contract.

    python3 experiments/scale_run.py --corpus synthetic --count 100000 --dim 64 --queries 100
    python3 experiments/scale_run.py --corpus sift1m --data-dir /data/sift

The harness generates or loads a base set, computes exact ground truth in
chunks, builds one MyceliumDB, measures search, and writes a validated
``mycelium-scale-run@1`` JSON result.
"""

from __future__ import annotations

import argparse
import hashlib
import gc
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mycelium  # noqa: E402
from experiments.scale_contract import validate_result  # noqa: E402
from mycelium import MyceliumDB  # noqa: E402
from experiments.rss import peak_rss_mb  # noqa: E402


def _cpu_name() -> str:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine() or "unknown"


def _ram_gb() -> float:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return round(int(line.split()[1]) / 1024 / 1024, 1)
    except OSError:
        pass
    return 1.0


def _code_version() -> str:
    try:
        sha = subprocess.check_output(
            ["git", "-c", "safe.directory=*", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        sha = "unknown"
    return f"{mycelium.__version__}+{sha}"


def _synthetic(count: int, dim: int, queries: int, seed: int):
    rng = np.random.default_rng(seed)
    base = rng.normal(size=(count, dim)).astype(np.float32)
    query = rng.normal(size=(queries, dim)).astype(np.float32)
    return base, query, {
        "name": "synthetic-gaussian",
        "dim": dim,
        "count": count,
        "synthetic": True,
        "seed": seed,
    }


def _read_fvecs(path: Path) -> np.ndarray:
    raw = np.fromfile(path, dtype=np.int32)
    if raw.size == 0:
        raise ValueError(f"empty fvecs file: {path}")
    width = int(raw[0])
    rows = raw.reshape(-1, width + 1)
    if not np.all(rows[:, 0] == width):
        raise ValueError(f"{path} is not a rectangular fvecs file")
    return rows[:, 1:].view(np.float32).reshape(len(rows), width)


def _read_ivecs(path: Path) -> np.ndarray:
    raw = np.fromfile(path, dtype=np.int32)
    width = int(raw[0])
    rows = raw.reshape(-1, width + 1)
    return rows[:, 1:]


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sift(data_dir: Path, queries: int | None, k: int, limit: int = 0):
    if data_dir.is_file():
        import h5py

        with h5py.File(data_dir, "r") as handle:
            base = handle["train"][:]
            query = handle["test"][:]
            neighbors = handle["neighbors"][:, :k]
        full_count = len(base)
        if limit:
            if limit < 1 or limit > full_count:
                raise ValueError(f"--limit must be between 1 and {full_count}")
            base = base[:limit]
            # Stored neighbors describe the full base set, so a subset must
            # recompute exact truth instead of using them.
            neighbors = None
        if queries:
            query = query[:queries]
            neighbors = neighbors[: len(query)] if neighbors is not None else None
        sha256 = os.environ.get("MYCELIUM_SIFT_SHA256") or _file_sha256(data_dir)
    else:
        base = _read_fvecs(data_dir / "sift_base.fvecs")
        full_count = len(base)
        if limit:
            if limit < 1 or limit > full_count:
                raise ValueError(f"--limit must be between 1 and {full_count}")
            base = base[:limit]
        query = _read_fvecs(data_dir / "sift_query.fvecs")
        if queries:
            query = query[:queries]
        neighbors = None
        neighbor_path = data_dir / "sift_groundtruth.ivecs"
        if neighbor_path.exists() and not limit:
            neighbors = _read_ivecs(neighbor_path)[: len(query), :k]
        sha256 = (
            os.environ.get("MYCELIUM_SIFT_SHA256")
            or _file_sha256(data_dir / "sift_base.fvecs")
        )
    name = "sift1m" if not limit or limit == full_count else "sift1m-subset"
    corpus = {
        "name": name,
        "dim": int(base.shape[1]),
        "count": int(len(base)),
        "synthetic": False,
        "sha256": sha256,
    }
    if limit and limit != full_count:
        corpus["subset"] = True
    return base, query, neighbors, corpus


def exact_top_k(base: np.ndarray, query: np.ndarray, k: int, chunk: int = 50000):
    base = np.asarray(base, dtype=np.float32)
    query = np.asarray(query, dtype=np.float32)
    base_norm = np.einsum("ij,ij->i", base, base)
    query_norm = np.einsum("ij,ij->i", query, query)
    best_dist = np.full((len(query), k), np.inf, dtype=np.float32)
    best_idx = np.full((len(query), k), -1, dtype=np.int64)
    for start in range(0, len(base), chunk):
        block = base[start : start + chunk]
        distances = (
            query_norm[:, None]
            + base_norm[start : start + chunk][None, :]
            - 2.0 * (query @ block.T)
        )
        take = min(k, distances.shape[1])
        local = np.argpartition(distances, take - 1, axis=1)[:, :take]
        local_dist = np.take_along_axis(distances, local, axis=1)
        merged_dist = np.concatenate([best_dist, local_dist], axis=1)
        merged_idx = np.concatenate([best_idx, local + start], axis=1)
        keep = np.argpartition(merged_dist, k - 1, axis=1)[:, :k]
        best_dist = np.take_along_axis(merged_dist, keep, axis=1)
        best_idx = np.take_along_axis(merged_idx, keep, axis=1)
    order = np.argsort(best_dist, axis=1)
    return np.take_along_axis(best_idx, order, axis=1)


def _rss_mb() -> float:
    return peak_rss_mb()


def run(args) -> dict:
    failures = []
    started = time.perf_counter()
    if args.corpus == "synthetic":
        base, query, corpus = _synthetic(
            args.count, args.dim, args.queries, args.seed
        )
        truth = None
    else:
        base, query, truth, corpus = _sift(
            Path(args.data_dir), args.queries, args.k, args.limit
        )
    truth_started = time.perf_counter()
    if truth is None:
        truth = exact_top_k(base, query, args.k, args.exact_chunk)
    truth_s = round(time.perf_counter() - truth_started, 3)

    path = Path(args.path)
    if path.exists():
        path.unlink()
    wal = Path(str(path) + ".wal")
    wal.unlink(missing_ok=True)
    options = {
        "index": args.index,
        "compact": args.compact,
        "fsync": False,
        "auto_flush": False,
    }
    if args.nprobe is not None:
        options["nprobe"] = args.nprobe
    if getattr(args, "nlist", None) is not None:
        options["nlist"] = args.nlist
    if getattr(args, "candidates", None) is not None:
        options["candidates"] = args.candidates
    build_started = time.perf_counter()
    with MyceliumDB(path, dim=int(base.shape[1]), **options) as db:
        batch = args.batch
        for start in range(0, len(base), batch):
            stop = min(start + batch, len(base))
            keys = [str(index) for index in range(start, stop)]
            db.put_many(keys, base[start:stop].tolist())
        db.flush()
        build_s = round(time.perf_counter() - build_started, 3)
        index_warm_s = None
        if getattr(args, "warm_index", False):
            warm_started = time.perf_counter()
            db.warm_index()
            index_warm_s = round(time.perf_counter() - warm_started, 3)

        max_rss = float(getattr(args, "max_rss_mb", 0) or 0)
        if max_rss and _rss_mb() > max_rss:
            raise RuntimeError(
                f"memory budget exceeded after build: {_rss_mb():.0f} MB > {max_rss:.0f} MB"
            )

        warmup = min(getattr(args, "warmup", 1), len(query))
        warmup_ms = 0.0
        for position in range(warmup):
            at = time.perf_counter()
            db.search(query[position], k=args.k)
            warmup_ms = max(warmup_ms, (time.perf_counter() - at) * 1000)

        latencies = []
        recalls = []
        candidates = []
        timings = []
        search_started = time.perf_counter()
        for position in range(warmup, len(query)):
            if max_rss and position % 100 == 0 and _rss_mb() > max_rss:
                raise RuntimeError(
                    f"memory budget exceeded during queries: {_rss_mb():.0f} MB > {max_rss:.0f} MB"
                )
            vector = query[position]
            at = time.perf_counter()
            hits = db.search(vector, k=args.k)
            latencies.append((time.perf_counter() - at) * 1000)
            expected = set(int(value) for value in truth[position][: args.k])
            actual = [int(hit.key) for hit in hits]
            recalls.append(
                len(expected.intersection(actual)) / max(1, len(expected))
            )
            counter = getattr(db.store._index, "last_candidate_count", None)
            if counter is not None:
                candidates.append(int(counter))
            timing = getattr(db.store._index, "last_timing", None)
            if timing:
                timings.append(dict(timing))
        search_s = time.perf_counter() - search_started
        count = len(db)
        index_ready = bool(db.stats()["index_ready"])
        snapshot_bytes = path.stat().st_size if path.exists() else 0
        wal_bytes = wal.stat().st_size if wal.exists() else 0
        if candidates:
            ratio = sum(candidates) / max(1, len(candidates)) / max(1, count)
            bytes_per_query = round(snapshot_bytes * min(1.0, ratio), 1)
        else:
            bytes_per_query = float(snapshot_bytes)
        store_index = db.store._index
        nlist = getattr(store_index, "nlist", None)
        nprobe = getattr(store_index, "nprobe", None)
        del store_index
        if nlist and nprobe:
            code_scan_bytes = round(
                snapshot_bytes * min(1.0, float(nprobe) / float(nlist)), 1
            )
        else:
            code_scan_bytes = float(snapshot_bytes)
        lane = f"{args.index}.{'compact' if args.compact else 'exact'}"

    del db
    gc.collect()

    ordered = np.sort(np.asarray(latencies, dtype=float))
    metrics = {
        "recall_at_10": round(float(np.mean(recalls)), 6),
        "qps": round(len(latencies) / max(search_s, 1e-9), 2),
        "p50_ms": round(float(np.percentile(ordered, 50)), 4),
        "p95_ms": round(float(np.percentile(ordered, 95)), 4),
        "p99_ms": round(float(np.percentile(ordered, 99)), 4),
        "max_ms": round(float(ordered[-1]), 4),
        "rss_mb": _rss_mb(),
        "build_s": build_s,
        "index_bytes": int(snapshot_bytes),
        "bytes_per_query": bytes_per_query,
        "code_scan_bytes": code_scan_bytes,
        "bytes_basis": "rerank_candidates" if candidates else "snapshot",
        "truth_s": truth_s,
        "warmup_ms": round(warmup_ms, 4),
        "index_warm_s": index_warm_s,
        "index_ready": index_ready,
        "wal_bytes": int(wal_bytes),
        "count": int(count),
    }
    if timings:
        metrics["query_breakdown_ms"] = {
            key: round(float(np.mean([row.get(key, 0.0) for row in timings])), 3)
            for key in sorted({key for row in timings for key in row})
        }
    reopen_s = None
    reopen_first_search_ms = None
    if getattr(args, "reopen", False):
        gc.collect()
        reopen_started = time.perf_counter()
        again = MyceliumDB(path, dim=int(base.shape[1]), **options)
        try:
            reopen_s = round(time.perf_counter() - reopen_started, 3)
            if len(query):
                at = time.perf_counter()
                again.search(query[0], k=args.k)
                reopen_first_search_ms = round((time.perf_counter() - at) * 1000, 3)
        finally:
            again.close()
    metrics["reopen_s"] = reopen_s
    metrics["reopen_first_search_ms"] = reopen_first_search_ms
    result = {
        "schema": "mycelium-scale-run@1",
        "code_version": _code_version(),
        "corpus": corpus,
        "lane": lane,
        "index": args.index,
        "hardware": {
            "cpu": _cpu_name(),
            "cores": os.cpu_count() or 1,
            "ram_gb": _ram_gb(),
            "disk": args.disk,
        },
        "runtime": {
            "python": platform.python_version(),
            "native": os.environ.get("MYCELIUM_NATIVE", "auto"),
            "node": None,
        },
        "metrics": metrics,
        "config": {
            "k": args.k,
            "queries": len(query),
            "warmup": warmup,
            "measured_queries": len(latencies),
            "batch": args.batch,
            "limit": getattr(args, "limit", 0),
            "nprobe": args.nprobe,
            "nlist": getattr(args, "nlist", None),
            "candidates": getattr(args, "candidates", None),
            "compact": bool(args.compact),
            "warm_index": bool(getattr(args, "warm_index", False)),
            "reopen": bool(getattr(args, "reopen", False)),
            "exact_chunk": args.exact_chunk,
            "total_s": round(time.perf_counter() - started, 3),
        },
        "failures": failures,
    }
    return validate_result(result)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", choices=["synthetic", "sift1m"], default="synthetic")
    parser.add_argument(
        "--data-dir",
        default="labs/data/sift",
        help="fvecs directory or one ann-benchmarks HDF5 file",
    )
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="use the first N SIFT base vectors (0 uses the whole file)",
    )
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--index", default="flat", choices=["auto", "flat", "ivf", "e8ivf"])
    parser.add_argument("--nprobe", type=int)
    parser.add_argument("--nlist", type=int)
    parser.add_argument("--candidates", type=int)
    parser.add_argument("--batch", type=int, default=10000)
    parser.add_argument(
        "--max-rss-mb",
        type=float,
        default=0,
        help="abort when process RSS exceeds this many MB (0 disables)",
    )
    parser.add_argument("--warm-index", action="store_true")
    parser.add_argument("--reopen", action="store_true")
    parser.add_argument("--exact-chunk", type=int, default=50000)
    parser.add_argument("--compact", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument("--path", default="labs/data/scale-run.db")
    parser.add_argument("--disk", default="unknown")
    parser.add_argument("--out", default="labs/data/scale-run.json")
    args = parser.parse_args(argv)
    try:
        result = run(args)
    except Exception as error:  # noqa: BLE001 — a failed run is a result
        result = {
            "schema": "mycelium-scale-run@1",
            "code_version": _code_version(),
            "corpus": {"name": args.corpus, "dim": args.dim, "count": args.count},
            "lane": args.index,
            "index": args.index,
            "hardware": {
                "cpu": _cpu_name(),
                "cores": os.cpu_count() or 1,
                "ram_gb": _ram_gb(),
            },
            "runtime": {"python": platform.python_version(), "native": None, "node": None},
            "metrics": {
                "recall_at_10": 0.0,
                "qps": 0.0,
                "p50_ms": 0.0,
                "p95_ms": 0.0,
                "p99_ms": 0.0,
                "rss_mb": _rss_mb(),
                "build_s": 0.0,
                "index_bytes": 0,
                "bytes_per_query": None,
            },
            "config": {},
            "failures": [
                {"stage": "run", "code": type(error).__name__, "error": str(error)}
            ],
        }
        try:
            validate_result(result)
        except Exception:
            pass
        print(json.dumps(result, indent=2))
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"{result['corpus']['name']} {result['index']} "
        f"recall@10={result['metrics']['recall_at_10']:.4f} "
        f"p50={result['metrics']['p50_ms']:.2f}ms "
        f"p99={result['metrics']['p99_ms']:.2f}ms "
        f"qps={result['metrics']['qps']:.1f} -> {out}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
