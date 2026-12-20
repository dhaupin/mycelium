"""Measure filtered ``search_batch`` with and without candidate gathering.

A single run builds a deterministic Gaussian corpus, payloads ``{"g": n % 100}``
and a flat index. It times both the public ``search_batch(where=...)`` call and
the direct ``store.nearest_batch_keys()`` ranking call for four filters. Digests
include the exact float hex value, so matching digests prove identical keys and
distances.

Alternating mode runs baseline and candidate source trees in separate
subprocesses, reverses their order each round, and reports the median per-case
speedup:

    PYTHONPATH=. python3 experiments/filtered_batch_subset_speed.py \
        --count 50000 --rounds 6 --trials 3 --cpu 0 --alternating-median \
        --baseline-source /tmp/filtered-batch-baseline-src \
        --baseline-native-dir /tmp/filtered-batch-baseline-native \
        --candidate-native-dir /tmp/filtered-batch-candidate \
        --out labs/data/filtered_batch_subset_50k.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-filtered-batch-speed@1"
ALTERNATING_SCHEMA = "mycelium-filtered-batch-alternating@1"
CASES = (
    ("equality_1pct", {"g": 1}),
    ("range_10pct", {"g": {"$lt": 10}}),
    ("or_pair_2pct", {"$or": [{"g": 1}, {"g": 2}]}),
    ("range_all", {"g": {"$gte": 0}}),
)


def _digest(rows) -> str:
    digest = hashlib.sha256()
    for row in rows:
        digest.update(f"row:{len(row)}\n".encode("ascii"))
        for match in row:
            digest.update(match.key.encode("utf-8"))
            digest.update(b":")
            digest.update(match.distance.hex().encode("ascii"))
            digest.update(b"\n")
    return digest.hexdigest()


def _timed_ms(function, trials: int):
    function()
    samples = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            started = time.perf_counter()
            result = function()
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def _build_corpus(count: int, dim: int, queries: int, seed: int):
    from mycelium import MyceliumDB

    root = tempfile.mkdtemp(prefix="mycelium-filtered-batch-")
    try:
        db = MyceliumDB.open(
            os.path.join(root, "db.npz"),
            dim=dim,
            index="flat",
            auto_flush=False,
            fsync=False,
            log=False,
        )
        try:
            rng = np.random.default_rng(seed)
            vectors = rng.normal(size=(count, dim)).astype(np.float32)
            width = max(6, len(str(count - 1)))
            keys = [f"k{index:0{width}d}" for index in range(count)]
            payloads = [{"g": index % 100} for index in range(count)]
            db.put_many(keys, vectors, payloads)
            db.store.build_payload_index()
            query_rng = np.random.default_rng(seed + 1)
            query_vectors = [
                query_rng.normal(size=dim).astype(np.float32)
                for _ in range(queries)
            ]
            del vectors, keys, payloads
        except BaseException:
            db.readonly = True
            db.close()
            raise
        return db, query_vectors, root
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def _native_info():
    from mycelium.store import native

    return {
        "mode": native.mode(),
        "available": native.available(),
        "batch_subset": bool(
            getattr(native, "supports_l2_subset_batch", lambda: False)()
        ),
    }


def _single_run(args) -> dict:
    if args.cpu is not None:
        try:
            os.sched_setaffinity(0, {args.cpu})
        except (AttributeError, OSError):
            pass
    from mycelium.filters import compile_where

    db, queries, root = _build_corpus(
        args.count, args.dim, args.queries, args.seed
    )
    try:
        results = []
        for name, where in CASES:
            predicate = compile_where(where)
            matching_keys = db._matching_keys(where, predicate)
            search_min, search_median, search_rows = _timed_ms(
                lambda: db.search_batch(queries, k=args.k, where=where),
                args.trials,
            )
            key_min, key_median, key_rows = _timed_ms(
                lambda: db.store.nearest_batch_keys(
                    queries, args.k, matching_keys
                ),
                args.trials,
            )
            search_digest = _digest(search_rows)
            key_digest = _digest(key_rows)
            if search_digest != key_digest:
                raise RuntimeError(
                    f"{name}: search_batch and nearest_batch_keys differ"
                )
            results.append(
                {
                    "case": name,
                    "where": where,
                    "candidate_count": len(matching_keys),
                    "search_batch_min_ms": search_min,
                    "search_batch_median_ms": search_median,
                    "nearest_keys_min_ms": key_min,
                    "nearest_keys_median_ms": key_median,
                    "digest": search_digest,
                    "hits_per_query": len(search_rows[0]) if search_rows else 0,
                }
            )
        receipt = {
            "schema": SCHEMA,
            "corpus": {
                "count": args.count,
                "dim": args.dim,
                "queries": args.queries,
                "k": args.k,
                "trials": args.trials,
                "seed": args.seed,
                "dtype": "float32",
                "payload": "g = index % 100",
                "index": "flat",
            },
            "native": _native_info(),
            "results": results,
        }
        return receipt
    finally:
        db.readonly = True
        db.close()
        shutil.rmtree(root, ignore_errors=True)


def _run_worker(source: Path, native_dir: Path, args) -> dict:
    env = os.environ.copy()
    paths = [str(source)]
    if native_dir is not None:
        paths.append(str(native_dir))
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["MYCELIUM_NATIVE"] = "on"
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--count",
        str(args.count),
        "--dim",
        str(args.dim),
        "--queries",
        str(args.queries),
        "--k",
        str(args.k),
        "--trials",
        str(args.trials),
        "--seed",
        str(args.seed),
    ]
    if args.cpu is not None:
        command.extend(["--cpu", str(args.cpu)])
    completed = subprocess.run(
        command, env=env, capture_output=True, text=True, check=False
    )
    if completed.returncode != 0:
        raise RuntimeError(
            f"worker failed ({source}): {completed.stderr[-2000:]}"
        )
    return json.loads(completed.stdout)


def _alternating(args) -> dict:
    baseline_source = Path(args.baseline_source).resolve()
    baseline_native = (
        Path(args.baseline_native_dir).resolve()
        if args.baseline_native_dir
        else None
    )
    candidate_source = (
        Path(args.candidate_source).resolve()
        if args.candidate_source
        else ROOT
    )
    candidate_native = (
        Path(args.candidate_native_dir).resolve()
        if args.candidate_native_dir
        else None
    )
    rounds = []
    for round_index in range(args.rounds):
        order = [("baseline", baseline_source, baseline_native)]
        order.append(("candidate", candidate_source, candidate_native))
        if round_index % 2:
            order.reverse()
        record = {"round": round_index + 1, "order": [item[0] for item in order]}
        for label, source, native_dir in order:
            worker = _run_worker(source, native_dir, args)
            record[label] = worker
        rounds.append(record)

    summary = []
    for case_index, (name, where) in enumerate(CASES):
        row = {"case": name, "where": where}
        for measure in ("search_batch", "nearest_keys"):
            base_values = [
                record["baseline"]["results"][case_index][f"{measure}_min_ms"]
                for record in rounds
            ]
            cand_values = [
                record["candidate"]["results"][case_index][f"{measure}_min_ms"]
                for record in rounds
            ]
            ratios = [
                base / candidate
                for base, candidate in zip(base_values, cand_values)
                if candidate
            ]
            row[measure] = {
                "baseline_ms": [round(value, 4) for value in base_values],
                "candidate_ms": [round(value, 4) for value in cand_values],
                "baseline_median_ms": round(statistics.median(base_values), 4),
                "candidate_median_ms": round(statistics.median(cand_values), 4),
                "speedup_median": round(statistics.median(ratios), 4),
                "speedup_min": round(min(ratios), 4),
                "speedup_max": round(max(ratios), 4),
            }
        digests = {
            record["baseline"]["results"][case_index]["digest"]
            for record in rounds
        } | {
            record["candidate"]["results"][case_index]["digest"]
            for record in rounds
        }
        row["digest_match"] = len(digests) == 1
        row["digest"] = rounds[0]["baseline"]["results"][case_index]["digest"]
        row["candidate_count"] = rounds[0]["baseline"]["results"][case_index][
            "candidate_count"
        ]
        summary.append(row)

    metadata = {
        "rounds": args.rounds,
        "cpu": args.cpu,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "baseline_native": rounds[0]["baseline"]["native"],
        "candidate_native": rounds[0]["candidate"]["native"],
    }
    return {
        "schema": ALTERNATING_SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "corpus": rounds[0]["baseline"]["corpus"],
        "measurement": metadata,
        "results": summary,
        "rounds": rounds,
    }


def _parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=16)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--seed", type=int, default=20261220)
    parser.add_argument("--cpu", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--alternating-median", action="store_true")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--baseline-native-dir", default=None)
    parser.add_argument("--candidate-source", default=None)
    parser.add_argument("--candidate-native-dir", default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    if args.count <= 0 or args.dim <= 0 or args.queries <= 0:
        raise SystemExit("count, dim, and queries must be positive")
    if args.k <= 0 or args.trials <= 0 or args.rounds <= 0:
        raise SystemExit("k, trials, and rounds must be positive")
    if args.alternating_median:
        if not args.baseline_source:
            raise SystemExit("--alternating-median needs --baseline-source")
        receipt = _alternating(args)
    else:
        receipt = _single_run(args)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
