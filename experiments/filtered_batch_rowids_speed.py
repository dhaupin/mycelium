"""Measure filtered ``search_batch`` with key-set gathering vs row-id candidates.

The old path builds exact matching keys and maps them back to row ids inside
``nearest_batch_keys``. The new path resolves exact payload-index matches
directly to sorted row ids in ``search_batch``.

    PYTHONPATH=. python3 -m experiments.filtered_batch_rowids_speed \
        --count 50000 --queries 4 --trials 2 --rounds 3 \
        --out labs/data/filtered_batch_rowids_50k.json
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
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

SCHEMA = "mycelium-filtered-batch-rowids@1"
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


def _build(count: int, dim: int, queries: int, seed: int):
    from mycelium import MyceliumDB

    root = tempfile.mkdtemp(prefix="mycelium-filtered-batch-rowids-")
    db = None
    try:
        db = MyceliumDB.open(
            os.path.join(root, "db.npz"),
            dim=dim,
            index="flat",
            auto_flush=False,
            fsync=False,
            log=False,
        )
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
        return db, query_vectors, root
    except BaseException:
        if db is not None:
            db.readonly = True
            db.close()
        shutil.rmtree(root, ignore_errors=True)
        raise


def _old_path(db, queries, k: int, where):
    from mycelium.filters import compile_where

    predicate = compile_where(where)
    matching_keys = db._matching_keys(where, predicate)
    if not matching_keys:
        return [[] for _ in queries]
    return db.store.nearest_batch_keys(queries, k, matching_keys)


def _timed(function, trials: int):
    function()
    samples = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            started = time.process_time()
            result = function()
            samples.append((time.process_time() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def _native_info():
    from mycelium.store import native

    return {
        "mode": native.mode(),
        "available": native.available(),
        "batch_subset": bool(
            getattr(native, "supports_l2_subset_batch", lambda: False)()
        ),
    }


def run(args) -> dict:
    if args.cpu is not None:
        try:
            os.sched_setaffinity(0, {args.cpu})
        except (AttributeError, OSError):
            pass
    from mycelium.filters import compile_where

    db, queries, root = _build(
        args.count, args.dim, args.queries, args.seed
    )
    try:
        results = []
        for name, where in CASES:
            old_values = []
            new_values = []
            digest = None
            candidate_count = len(
                db._matching_keys(where, compile_where(where))
            )
            for round_index in range(args.rounds):
                order = [("old", _old_path), ("new", None)]
                if round_index % 2:
                    order.reverse()
                for label, function in order:
                    if function is None:
                        runner = lambda: db.search_batch(
                            queries, k=args.k, where=where
                        )
                    else:
                        runner = lambda: function(
                            db, queries, args.k, where
                        )
                    minimum, median, rows = _timed(runner, args.trials)
                    current_digest = _digest(rows)
                    if digest is None:
                        digest = current_digest
                    elif digest != current_digest:
                        raise RuntimeError(f"{name}: {label} digest differs")
                    if label == "old":
                        old_values.append(median)
                    else:
                        new_values.append(median)
            old_median = statistics.median(old_values)
            new_median = statistics.median(new_values)
            ratios = [
                old / new
                for old, new in zip(old_values, new_values)
                if new
            ]
            results.append(
                {
                    "case": name,
                    "where": where,
                    "candidate_count": candidate_count,
                    "old_ms": [round(value, 4) for value in old_values],
                    "new_ms": [round(value, 4) for value in new_values],
                    "old_median_ms": round(old_median, 4),
                    "new_median_ms": round(new_median, 4),
                    "speedup_median": round(statistics.median(ratios), 4),
                    "speedup_min": round(min(ratios), 4),
                    "speedup_max": round(max(ratios), 4),
                    "digest_match": True,
                    "digest": digest,
                }
            )
        return {
            "schema": SCHEMA,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "corpus": {
                "count": args.count,
                "dim": args.dim,
                "queries": args.queries,
                "k": args.k,
                "seed": args.seed,
                "trials": args.trials,
                "rounds": args.rounds,
                "dtype": "float32",
                "payload": "g = index % 100",
                "index": "flat",
            },
            "native": _native_info(),
            "platform": platform.platform(),
            "python": platform.python_version(),
            "results": results,
        }
    finally:
        db.readonly = True
        db.close()
        shutil.rmtree(root, ignore_errors=True)


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=64)
    parser.add_argument("--queries", type=int, default=4)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261220)
    parser.add_argument("--trials", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--cpu", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    if min(args.count, args.dim, args.queries, args.k, args.trials, args.rounds) <= 0:
        raise SystemExit("all numeric arguments must be positive")
    receipt = run(args)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
