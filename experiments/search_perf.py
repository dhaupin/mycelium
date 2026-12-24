"""Measure the search plan frontier for one fixed corpus.

The harness builds one E8-IVF store, computes exact top-k truth, then sweeps
IVF probe counts, candidate caps, and the adaptive-probe threshold against that
same index. It writes a ``mycelium-search-perf@1`` receipt so a planner choice
is evidence, not a guess.

    python -m experiments.search_perf --count 100000 --dim 64 --queries 200
    python -m experiments.search_perf --corpus digits
    python -m experiments.search_perf --corpus sift1m --data-dir /data/sift.hdf5
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mycelium  # noqa: E402
from experiments.scale_run import (  # noqa: E402
    _code_version,
    _cpu_name,
    _ram_gb,
    _rss_mb,
    _sift,
    exact_top_k,
)
from mycelium import MyceliumDB  # noqa: E402
from mycelium.store import native  # noqa: E402

SCHEMA = "mycelium-search-perf@1"
HARNESS_VERSION = "1"
DEFAULT_K = 10
PROVENANCE_SCHEMA = "mycelium-search-perf-provenance@1"
SOURCE_SCHEMA = "mycelium-search-perf-source@1"

# Source files whose behavior can change the measured search path or the
# benchmark result. The list is explicit so a stale baseline names the files
# that changed instead of silently comparing against old code.
PROVENANCE_SOURCES = (
    "experiments/scale_run.py",
    "experiments/search_perf.py",
    "mycelium/db.py",
    "mycelium/store/codecs.py",
    "mycelium/store/e8_index.py",
    "mycelium/store/ivf.py",
    "mycelium/store/kv.py",
    "mycelium/store/l2.py",
    "mycelium/store/lane_spec.py",
    "mycelium/store/native.py",
    "mycelium/store/packed.py",
)
CORPUS_CONFIG_KEYS = (
    "name",
    "dim",
    "count",
    "clusters",
    "noise",
    "seed",
    "synthetic",
    "source",
    "queries",
)
BENCH_CONFIG_KEYS = (
    "k",
    "index",
    "nlist",
    "cell_scale",
    "affine",
    "train_sample",
    "index_seed",
    "batch",
    "queries",
    "matrix",
)


def source_fingerprint(root: Path | str = ROOT) -> dict:
    """Hash the explicit performance-relevant source list in a repo tree."""
    base = Path(root)
    files: dict[str, str] = {}
    for relative in sorted(PROVENANCE_SOURCES):
        path = base / relative
        try:
            raw = path.read_bytes()
        except OSError as error:
            raise ValueError(f"cannot read provenance source {relative}: {error}") from error
        files[relative] = hashlib.sha256(raw).hexdigest()
    return {
        "schema": SOURCE_SCHEMA,
        "algorithm": "sha256",
        "files": files,
        "sha256": source_aggregate(files),
    }


def source_aggregate(files: dict[str, str]) -> str:
    """Return one aggregate digest for a sorted path -> sha256 mapping."""
    digest = hashlib.sha256()
    for relative in sorted(files):
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(str(files[relative]).lower().encode("ascii"))
        digest.update(b"\n")
    return digest.hexdigest()


def normalized_config(
    corpus: dict,
    config: dict,
    *,
    runtime: dict | None = None,
) -> dict:
    """Keep only result-affecting corpus, benchmark, and runtime fields."""
    return {
        "corpus": {
            key: corpus[key] for key in CORPUS_CONFIG_KEYS if key in corpus
        },
        "benchmark": {
            key: config[key] for key in BENCH_CONFIG_KEYS if key in config
        },
        "runtime": {"native": (runtime or {}).get("native")},
    }


def git_state(root: Path | str = ROOT) -> tuple[str, bool]:
    """Return (HEAD commit or 'unknown', whether tracked files are dirty)."""
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if commit.returncode != 0:
            return "unknown", False
        status = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        dirty = bool(status.stdout.strip()) if status.returncode == 0 else True
        return commit.stdout.strip(), dirty
    except (OSError, subprocess.SubprocessError):
        return "unknown", False


def percentile(values, fraction: float) -> float:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return 0.0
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
    return {
        "count": len(values),
        "p50_ms": round(percentile(values, 0.50), 3),
        "p95_ms": round(percentile(values, 0.95), 3),
        "p99_ms": round(percentile(values, 0.99), 3),
        "max_ms": round(max(values), 3) if values else 0.0,
    }


def synthetic_corpus(
    *,
    count: int,
    dim: int,
    queries: int,
    clusters: int,
    noise: float,
    seed: int,
):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim)).astype(np.float32)
    labels = rng.integers(0, clusters, size=count)
    base = centers[labels] + noise * rng.normal(size=(count, dim)).astype(np.float32)
    query_labels = rng.integers(0, clusters, size=queries)
    query = centers[query_labels] + noise * rng.normal(
        size=(queries, dim)
    ).astype(np.float32)
    return base, query, {
        "name": "synthetic-clustered",
        "dim": dim,
        "count": count,
        "clusters": clusters,
        "noise": noise,
        "seed": seed,
        "synthetic": True,
    }


def digits_corpus(*, queries: int, seed: int):
    from sklearn.datasets import load_digits

    data = load_digits().data.astype(np.float32)
    data = (data - data.mean(axis=0)) / (data.std(axis=0) + 1e-9)
    order = np.random.default_rng(seed).permutation(len(data))
    n_query = min(queries, len(data) // 3)
    query = data[order[:n_query]]
    base = data[order[n_query:]]
    return base, query, {
        "name": "sklearn-digits",
        "dim": int(data.shape[1]),
        "count": int(len(base)),
        "queries": int(len(query)),
        "seed": seed,
        "synthetic": False,
        "source": "sklearn.datasets.load_digits",
    }


def corpus_hash(base: np.ndarray, query: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(np.asarray(base, dtype=np.float32).tobytes())
    digest.update(np.asarray(query, dtype=np.float32).tobytes())
    return digest.hexdigest()


def load_corpus(args):
    if args.corpus == "synthetic":
        base, query, meta = synthetic_corpus(
            count=args.count,
            dim=args.dim,
            queries=args.queries,
            clusters=args.clusters,
            noise=args.noise,
            seed=args.seed,
        )
        return base, query, None, meta
    if args.corpus == "digits":
        base, query, meta = digits_corpus(queries=args.queries, seed=args.seed)
        return base, query, None, meta
    if args.corpus == "sift1m":
        if not args.data_dir:
            raise SystemExit("--corpus sift1m needs --data-dir")
        base, query, truth, meta = _sift(
            Path(args.data_dir), args.queries, args.k, args.limit
        )
        return base, query, truth, meta
    raise SystemExit(f"unknown corpus: {args.corpus}")


def build_matrix(quick: bool = False) -> list[dict]:
    nprobes = [1, 2, 4, 6] if quick else [1, 2, 4, 6, 8, 12, 16]
    candidate_caps = [50, 150, 300] if quick else [50, 100, 150, 300, 600]
    adaptive_bases = [2, 4] if quick else [2, 4, 6]
    adaptive_thresholds = [1.25, 1.5] if quick else [1.25, 1.5, 2.0, 3.0]
    adaptive_caps = [150, 300] if quick else [150, 300, 600]

    plans: list[dict] = []
    for nprobe in nprobes:
        for candidates in candidate_caps:
            plans.append(
                {
                    "kind": "fixed",
                    "nprobe": nprobe,
                    "candidates": candidates,
                    "adaptive_nprobe": None,
                    "adaptive_extra": 0,
                }
            )
    for base in adaptive_bases:
        for threshold in adaptive_thresholds:
            for candidates in adaptive_caps:
                plans.append(
                    {
                        "kind": "adaptive",
                        "nprobe": base,
                        "candidates": candidates,
                        "adaptive_nprobe": threshold,
                        "adaptive_extra": 2,
                    }
                )
    unique = {json.dumps(plan, sort_keys=True): plan for plan in plans}
    return [unique[key] for key in sorted(unique)]


def _set_plan(index, plan: dict) -> None:
    index.nprobe = int(plan["nprobe"])
    index.candidates = int(plan["candidates"])
    index.adaptive_nprobe = plan["adaptive_nprobe"]
    index.adaptive_extra = int(plan.get("adaptive_extra") or 2)


def measure_plan(
    db: MyceliumDB,
    queries: np.ndarray,
    truth: np.ndarray,
    plan: dict,
    *,
    k: int,
) -> dict:
    db.store._ensure_index()
    index = db.store._index
    _set_plan(index, plan)

    # Warm this plan's query path; the index itself was warmed before the sweep.
    db.search(queries[0], k=k)

    latencies: list[float] = []
    recalls: list[float] = []
    scanned: list[int] = []
    candidate_counts: list[int] = []
    scan_ms: list[float] = []
    rerank_ms: list[float] = []
    started = time.perf_counter()
    for position, vector in enumerate(queries):
        at = time.perf_counter()
        hits = db.search(vector, k=k)
        latencies.append((time.perf_counter() - at) * 1000.0)
        expected = set(int(value) for value in truth[position][:k])
        got = {int(hit.key) for hit in hits}
        recalls.append(len(expected & got) / k)
        scanned.append(int(getattr(index, "last_scanned", 0)))
        candidate_counts.append(int(getattr(index, "last_candidate_count", 0)))
        timing = getattr(index, "last_timing", {}) or {}
        scan_ms.append(float(timing.get("scan_ms", 0.0)))
        rerank_ms.append(float(timing.get("rerank_ms", 0.0)))
    elapsed = time.perf_counter() - started
    latency = latency_summary(latencies)
    mean_candidates = float(np.mean(candidate_counts)) if candidate_counts else 0.0
    mean_scanned = float(np.mean(scanned)) if scanned else 0.0
    return {
        "plan": plan,
        "queries": len(queries),
        "recall_at_10": round(float(np.mean(recalls)), 6),
        "qps": round(len(queries) / elapsed, 3) if elapsed else 0.0,
        **latency,
        "mean_scanned": round(mean_scanned, 1),
        "mean_candidates": round(mean_candidates, 1),
        "bytes_per_query": round(mean_candidates * db.dim * 4, 1),
        "scan_bytes_per_query": round(mean_scanned * db.dim * 4, 1),
        "bytes_basis": "decoded float32 rows (candidate rerank, then scan upper bound)",
        "mean_scan_ms": round(float(np.mean(scan_ms)), 3),
        "mean_rerank_ms": round(float(np.mean(rerank_ms)), 3),
    }


def choose_plan(
    rows: list[dict],
    *,
    recall_target: float | None = None,
    p99_budget_ms: float | None = None,
    max_candidates: int | None = None,
) -> dict | None:
    """Pick the lowest-p99 measured plan that meets the stated constraints."""
    eligible = []
    for row in rows:
        if recall_target is not None and row["recall_at_10"] < recall_target:
            continue
        if p99_budget_ms is not None and row["p99_ms"] > p99_budget_ms:
            continue
        if max_candidates is not None and row["plan"]["candidates"] > max_candidates:
            continue
        eligible.append(row)
    if not eligible:
        return None
    return min(
        eligible,
        key=lambda row: (
            row["p99_ms"],
            row["p50_ms"],
            row["plan"]["candidates"],
            row["plan"]["nprobe"],
        ),
    )


def normalize_plan(plan: dict) -> dict:
    """Return a comparable plan dict with only the planner fields."""
    if not isinstance(plan, dict):
        raise ValueError("plan must be an object")
    kind = plan.get("kind")
    if kind not in ("fixed", "adaptive"):
        raise ValueError("plan.kind must be fixed or adaptive")
    return {
        "kind": kind,
        "nprobe": int(plan.get("nprobe")),
        "candidates": int(plan.get("candidates")),
        "adaptive_nprobe": plan.get("adaptive_nprobe"),
        "adaptive_extra": int(plan.get("adaptive_extra") or 0),
    }


def plans_match(left: dict, right: dict) -> bool:
    return normalize_plan(left) == normalize_plan(right)


def load_pinned_plan(path: Path) -> dict:
    """Read ``chosen.plan`` from a baseline ``mycelium-search-perf@1`` receipt."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"cannot read baseline receipt: {error}") from error
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ValueError(f"baseline receipt schema must be {SCHEMA}")
    chosen = data.get("chosen")
    plan = chosen.get("plan") if isinstance(chosen, dict) else None
    if not isinstance(plan, dict):
        raise ValueError("baseline receipt needs chosen.plan")
    try:
        normalized = normalize_plan(plan)
    except (TypeError, ValueError) as error:
        raise ValueError(f"invalid baseline chosen.plan: {error}") from error
    if normalized["nprobe"] < 1 or normalized["candidates"] < 1:
        raise ValueError("baseline chosen.plan needs positive nprobe and candidates")
    if normalized["kind"] == "fixed":
        normalized["adaptive_nprobe"] = None
        normalized["adaptive_extra"] = 0
    elif normalized["adaptive_nprobe"] is None:
        raise ValueError("adaptive baseline plan needs adaptive_nprobe")
    return normalized


def run(args) -> dict:
    base, queries, truth, corpus = load_corpus(args)
    if truth is None:
        truth = exact_top_k(base, queries, args.k)
    digest = corpus_hash(base, queries)

    path = Path(args.path)
    path.unlink(missing_ok=True)
    Path(str(path) + ".wal").unlink(missing_ok=True)
    options = {
        "index": getattr(args, "index", "e8ivf"),
        "compact": True,
        "fsync": False,
        "auto_flush": False,
        "persist_index": False,
        "cell_scale": getattr(args, "cell_scale", 1.0),
        "affine": not getattr(args, "no_affine", False),
        "train_sample": getattr(args, "train_sample", 10000),
        "seed": getattr(args, "index_seed", 0),
    }
    if getattr(args, "nlist", None) is not None:
        options["nlist"] = args.nlist
    build_started = time.perf_counter()
    with MyceliumDB(path, dim=int(base.shape[1]), **options) as db:
        for start in range(0, len(base), args.batch):
            stop = min(start + args.batch, len(base))
            db.put_many(
                [str(index) for index in range(start, stop)],
                base[start:stop],
            )
        db.flush()
        warm_started = time.perf_counter()
        db.warm_index()
        warm_s = round(time.perf_counter() - warm_started, 3)
        build_s = round(time.perf_counter() - build_started, 3)
        resolved_nlist = getattr(db.store._index, "nlist", None)
        matrix = build_matrix(quick=args.matrix == "quick")
        pinned = getattr(args, "pinned_plan", None)
        if pinned is not None and not any(plans_match(plan, pinned) for plan in matrix):
            matrix.append(pinned)
        rows = [
            measure_plan(db, queries, truth, plan, k=args.k) for plan in matrix
        ]
        snapshot_bytes = path.stat().st_size if path.exists() else 0

    corpus_block = {**corpus, "hash": digest, "queries": int(len(queries))}
    runtime_block = {
        "python": platform.python_version(),
        "native": native.mode(),
        "native_available": native.available(),
    }
    config_block = {
        "k": args.k,
        "index": getattr(args, "index", "e8ivf"),
        "nlist": resolved_nlist,
        "cell_scale": getattr(args, "cell_scale", 1.0),
        "affine": not getattr(args, "no_affine", False),
        "train_sample": getattr(args, "train_sample", 10000),
        "index_seed": getattr(args, "index_seed", 0),
        "batch": args.batch,
        "queries": int(len(queries)),
        "matrix": args.matrix,
        "pinned_plan": getattr(args, "pinned_plan", None),
        "snapshot_bytes": snapshot_bytes,
        "build_s": build_s,
        "warm_s": warm_s,
        "rss_mb": _rss_mb(),
    }
    commit, dirty = git_state(ROOT)
    receipt = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "harness_version": HARNESS_VERSION,
        "code_version": _code_version(),
        "corpus": corpus_block,
        "lane": f"{getattr(args, 'index', 'e8ivf')}.compact",
        "index": getattr(args, "index", "e8ivf"),
        "hardware": {
            "cpu": _cpu_name(),
            "cores": len(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else os.cpu_count(),
            "ram_gb": _ram_gb(),
        },
        "runtime": runtime_block,
        "config": config_block,
        "provenance": {
            "schema": PROVENANCE_SCHEMA,
            "git_commit": commit,
            "git_dirty": dirty,
            "harness_version": HARNESS_VERSION,
            "corpus_hash": digest,
            "config": normalized_config(
                corpus_block, config_block, runtime=runtime_block
            ),
            "source": source_fingerprint(ROOT),
        },
        "rows": rows,
    }
    return receipt


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", choices=("synthetic", "digits", "sift1m"), default="synthetic")
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--clusters", type=int, default=32)
    parser.add_argument("--noise", type=float, default=0.35)
    parser.add_argument("--seed", type=int, default=20261214)
    parser.add_argument("--k", type=int, default=DEFAULT_K)
    parser.add_argument("--index", choices=("e8ivf", "auto"), default="e8ivf")
    parser.add_argument("--nlist", type=int)
    parser.add_argument("--cell-scale", type=float, default=1.0)
    parser.add_argument("--no-affine", action="store_true")
    parser.add_argument("--train-sample", type=int, default=10000)
    parser.add_argument("--index-seed", type=int, default=0)
    parser.add_argument("--batch", type=int, default=10000)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--matrix", choices=("quick", "full"), default="full")
    parser.add_argument("--path", type=Path, default=Path("/tmp/mycelium-search-perf.npz"))
    parser.add_argument("--out", type=Path, default=ROOT / "labs/data/search_perf.json")
    parser.add_argument("--recall-target", type=float, default=0.98)
    parser.add_argument("--p99-budget-ms", type=float, default=10.0)
    parser.add_argument("--max-candidates", type=int)
    parser.add_argument(
        "--pin-baseline-plan",
        type=Path,
        default=None,
        metavar="RECEIPT",
        help="measure the baseline receipt's chosen.plan and select that row",
    )
    args = parser.parse_args(argv)

    try:
        pinned = (
            load_pinned_plan(args.pin_baseline_plan)
            if args.pin_baseline_plan
            else None
        )
    except ValueError as error:
        parser.error(str(error))
    args.pinned_plan = pinned
    receipt = run(args)
    if pinned is not None:
        chosen = next(
            row for row in receipt["rows"] if plans_match(row["plan"], pinned)
        )
        receipt["pinned_plan"] = pinned
    else:
        chosen = choose_plan(
            receipt["rows"],
            recall_target=args.recall_target,
            p99_budget_ms=args.p99_budget_ms,
            max_candidates=args.max_candidates,
        )
    receipt["chosen"] = chosen
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "schema": receipt["schema"],
                "corpus": receipt["corpus"]["name"],
                "rows": len(receipt["rows"]),
                "recall_target": args.recall_target,
                "p99_budget_ms": args.p99_budget_ms,
                "pinned_plan": pinned,
                "chosen": chosen,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
