"""External ANN baselines under the S2 contract.

Runs FAISS flat, IVF-PQ, IVF-flat, and HNSW on the same SIFT1M base and query
split as ``experiments/scale_run.py``. Parameters are tuned on a disjoint query
slice, then measured on the evaluation slice.

    python -m experiments.baselines --data /workspace/data/sift-128-euclidean.hdf5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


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
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=ROOT,
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        sha = "unknown"
    try:
        import mycelium

        version = mycelium.__version__
    except Exception:
        version = "unknown"
    return f"{version}+{sha}"


def _rss_mb() -> float:
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load(path: Path, eval_queries: int, tune_queries: int, k: int):
    import h5py

    with h5py.File(path, "r") as handle:
        base = np.asarray(handle["train"][:], dtype=np.float32)
        query = np.asarray(handle["test"][:], dtype=np.float32)
        neighbors = np.asarray(handle["neighbors"][:, :k], dtype=np.int64)
    if eval_queries + tune_queries > len(query):
        raise ValueError("eval + tune queries exceed the corpus query count")
    eval_q = query[:eval_queries]
    eval_truth = neighbors[:eval_queries]
    tune_q = query[eval_queries : eval_queries + tune_queries]
    tune_truth = neighbors[eval_queries : eval_queries + tune_queries]
    return base, eval_q, eval_truth, tune_q, tune_truth


def _recall(actual: np.ndarray, truth: np.ndarray, k: int) -> float:
    scores = []
    for got, want in zip(actual[:, :k], truth[:, :k]):
        scores.append(len(set(int(x) for x in got) & set(int(x) for x in want)) / k)
    return float(np.mean(scores))


def _latencies(index, queries: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    values = []
    out = np.empty((len(queries), k), dtype=np.int64)
    for position, vector in enumerate(queries):
        started = time.perf_counter()
        _, ids = index.search(vector.reshape(1, -1), k)
        values.append((time.perf_counter() - started) * 1000.0)
        out[position] = ids[0]
    return np.asarray(values), out


def _metrics(latencies: np.ndarray, actual: np.ndarray, truth: np.ndarray, k: int) -> dict:
    total = float(latencies.sum()) / 1000.0
    return {
        "recall_at_10": round(_recall(actual, truth, k), 4),
        "qps": round(len(latencies) / total, 2) if total else 0.0,
        "p50_ms": round(float(np.percentile(latencies, 50)), 4),
        "p95_ms": round(float(np.percentile(latencies, 95)), 4),
        "p99_ms": round(float(np.percentile(latencies, 99)), 4),
        "max_ms": round(float(latencies.max()), 4),
    }


def _index_bytes(index) -> int:
    import faiss

    return int(np.asarray(faiss.serialize_index(index)).nbytes)


def _build_flat(base: np.ndarray):
    import faiss

    index = faiss.IndexFlatL2(base.shape[1])
    index.add(base)
    return index, {"index": "flat", "params": {}}


def _build_ivf(base: np.ndarray, kind: str, nlist: int = 1024, m: int = 16, nbits: int = 8):
    import faiss

    quantizer = faiss.IndexFlatL2(base.shape[1])
    if kind == "ivfpq":
        index = faiss.IndexIVFPQ(quantizer, base.shape[1], nlist, m, nbits)
    else:
        index = faiss.IndexIVFFlat(quantizer, base.shape[1], nlist, faiss.METRIC_L2)
    index.train(base)
    index.add(base)
    return index, {"index": kind, "params": {"nlist": nlist, "m": m, "nbits": nbits} if kind == "ivfpq" else {"nlist": nlist}}


def _build_hnsw(base: np.ndarray, m: int = 32, ef_construction: int = 200):
    import faiss

    index = faiss.IndexHNSWFlat(base.shape[1], m)
    index.hnsw.efConstruction = ef_construction
    index.add(base)
    return index, {"index": "hnsw", "params": {"M": m, "efConstruction": ef_construction}}


def _tune(index, kind: str, tune_q, tune_truth, k: int, target: float):
    if kind == "flat":
        return {"selected": None, "trials": [], "target_recall": target}, None
    candidates = (
        [1, 2, 4, 8, 16, 32, 64, 128, 256]
        if kind in {"ivfpq", "ivfflat"}
        else [16, 32, 64, 128, 256, 512]
    )
    best = None
    trials = []
    for value in candidates:
        if kind in {"ivfpq", "ivfflat"}:
            index.nprobe = value
            key = "nprobe"
        else:
            index.hnsw.efSearch = value
            key = "efSearch"
        # Warm up one query so allocator and thread pool effects do not skew p50.
        index.search(tune_q[0].reshape(1, -1), k)
        latencies, actual = _latencies(index, tune_q, k)
        metrics = _metrics(latencies, actual, tune_truth, k)
        row = {key: value, **metrics}
        trials.append(row)
        if metrics["recall_at_10"] >= target:
            if best is None or metrics["p50_ms"] < best[0]["p50_ms"]:
                best = (row, value, key)
    if best is None:
        row = max(trials, key=lambda item: (item["recall_at_10"], -item["p50_ms"]))
        key = "nprobe" if kind in {"ivfpq", "ivfflat"} else "efSearch"
        best = (row, row[key], key)
    return {"selected": best[0], "trials": trials, "target_recall": target}, best


def run(args) -> dict:
    import faiss

    faiss.omp_set_num_threads(args.threads)
    path = Path(args.data)
    base, eval_q, eval_truth, tune_q, tune_truth = _load(
        path, args.eval_queries, args.tune_queries, args.k
    )
    corpus = {
        "name": "sift1m",
        "dim": int(base.shape[1]),
        "count": int(len(base)),
        "sha256": args.sha256 or _sha256(path),
        "queries_eval": int(len(eval_q)),
        "queries_tune": int(len(tune_q)),
        "ground_truth": "ann-benchmarks neighbors; exact squared L2",
    }
    hardware = {
        "cpu": _cpu_name(),
        "cores": args.threads,
        "ram_gb": _ram_gb(),
        "disk": "nvme",
    }
    runs = []
    for kind in args.indexes:
        started = time.perf_counter()
        if kind == "flat":
            index, config = _build_flat(base)
        elif kind == "ivfpq":
            index, config = _build_ivf(base, "ivfpq", args.nlist, args.ivfpq_m, args.ivfpq_nbits)
        elif kind == "ivfflat":
            index, config = _build_ivf(base, "ivfflat", args.nlist)
        elif kind == "hnsw":
            index, config = _build_hnsw(base, args.hnsw_m, args.hnsw_ef_construction)
        else:
            raise ValueError(f"unknown index: {kind}")
        build_s = round(time.perf_counter() - started, 3)
        tuning, best = _tune(index, kind, tune_q, tune_truth, args.k, args.target_recall)
        if kind != "flat":
            row, value, key = best
            if value is not None:
                if kind in {"ivfpq", "ivfflat"}:
                    index.nprobe = value
                else:
                    index.hnsw.efSearch = value
                config["params"][key] = value
        # Warm up then measure the disjoint evaluation slice.
        index.search(eval_q[0].reshape(1, -1), args.k)
        latencies, actual = _latencies(index, eval_q, args.k)
        metrics = _metrics(latencies, actual, eval_truth, args.k)
        runs.append(
            {
                "schema": "mycelium-baseline-run@1",
                "code_version": _code_version(),
                "engine": "faiss",
                "engine_version": faiss.__version__,
                "corpus": corpus,
                "hardware": hardware,
                "runtime": {"python": platform.python_version(), "threads": args.threads},
                "config": {**config, "tuning": tuning},
                "metrics": {
                    **metrics,
                    "build_s": build_s,
                    "index_bytes": _index_bytes(index),
                    "rss_mb": _rss_mb(),
                    "total_s": round(time.perf_counter() - started, 3),
                },
                "failures": [],
            }
        )
        print(json.dumps({"index": kind, "config": config, "metrics": metrics}, sort_keys=True))
    return {
        "schema": "mycelium-baselines@1",
        "corpus": corpus,
        "hardware": hardware,
        "runs": runs,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="/workspace/data/sift-128-euclidean.hdf5")
    parser.add_argument("--eval-queries", type=int, default=1000)
    parser.add_argument("--tune-queries", type=int, default=200)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--nlist", type=int, default=1024)
    parser.add_argument("--ivfpq-m", type=int, default=16)
    parser.add_argument("--ivfpq-nbits", type=int, default=8)
    parser.add_argument("--hnsw-m", type=int, default=32)
    parser.add_argument("--hnsw-ef-construction", type=int, default=200)
    parser.add_argument("--target-recall", type=float, default=0.95)
    parser.add_argument("--indexes", nargs="+", default=["flat", "ivfflat", "ivfpq", "hnsw"])
    parser.add_argument("--sha256", default="")
    parser.add_argument("--out", default="labs/data/s2_baselines.json")
    args = parser.parse_args(argv)
    result = run(args)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
