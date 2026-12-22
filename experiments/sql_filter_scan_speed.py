"""Measure SQL pushed-filter row reads with and without boundary payload copies.

The SQL executor still reaches the public ``db.scan()`` page boundary for
pushed payload filters. That boundary deep-copies every returned payload. This
harness builds one deterministic 50k-row corpus and times filtered row scans,
key-range filters, and filtered joins. Result digests include every column and
row value, so matching digests across baseline and candidate trees prove the
answers did not change.

Alternating mode runs baseline and candidate source trees in separate
subprocesses, reverses their order each round, and reports the median per-case
speedup:

    PYTHONPATH=. python3 experiments/sql_filter_scan_speed.py \\
        --count 50000 --rounds 6 --trials 3 --cpu 0 --alternating-median \\
        --baseline-source ../filter-refs-base --candidate-source . \\
        --out labs/data/sql_filter_scan_50k.json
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

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-sql-filter-scan-speed@1"
ALTERNATING_SCHEMA = "mycelium-sql-filter-scan-alternating@1"
CASES = (
    (
        "filtered_scan_rows",
        "SELECT id, n, s FROM docs WHERE n < 500",
    ),
    (
        "filtered_range_rows",
        "SELECT id, n FROM docs WHERE id >= 'k005000' AND id < 'k045000' "
        "AND n < 500",
    ),
    (
        "filtered_range_page",
        "SELECT id, n FROM docs WHERE id >= 'k005000' AND id < 'k045000' "
        "AND n < 500 ORDER BY id LIMIT 1000",
    ),
    (
        "filtered_join_rows",
        "SELECT a.id, b.n FROM docs a JOIN docs b ON a.id = b.id "
        "WHERE a.n < 250 LIMIT 500",
    ),
    (
        "filtered_join_probe_rows",
        "SELECT a.id, b.n FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.id = 'k000001'",
    ),
    (
        "filtered_join_both_rows",
        "SELECT a.id, b.n FROM docs a JOIN docs b "
        "ON a.tenant = b.tenant AND a.n = b.n "
        "WHERE a.n < 250 AND b.n < 250 LIMIT 1000",
    ),
    (
        "filtered_join_count",
        "SELECT count(*) FROM docs a JOIN docs b ON a.tenant = b.tenant "
        "WHERE a.n < 50 AND b.n < 50",
    ),
)


def _digest(result) -> str:
    digest = hashlib.sha256()
    digest.update(
        json.dumps([column.name for column in result.columns]).encode("utf-8")
    )
    for row in result.rows:
        digest.update(
            json.dumps(list(row), sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
        )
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


def _build_corpus(count: int, dim: int, seed: int):
    import random

    from mycelium import MyceliumDB

    root = tempfile.mkdtemp(prefix="mycelium-sql-filter-scan-")
    try:
        rng = random.Random(seed)
        db = MyceliumDB.open(
            os.path.join(root, "db.npz"),
            dim=dim,
            compact=False,
            auto_flush=False,
            fsync=False,
            log=False,
        )
        try:
            width = max(6, len(str(count - 1)))
            keys = [f"k{index:0{width}d}" for index in range(count)]
            vectors = [[rng.random() for _ in range(dim)] for _ in range(count)]
            payloads = [
                {
                    "tenant": f"t{index % 20}",
                    "n": index % 1000,
                    "s": f"name{index % 1000:04d}",
                    "score": float(index % 100),
                }
                for index in range(count)
            ]
            db.put_many(keys, vectors, payloads)
            del keys, vectors, payloads
        except BaseException:
            db.readonly = True
            db.close()
            raise
        return db, root
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def _single_run(args) -> dict:
    if args.cpu is not None:
        try:
            os.sched_setaffinity(0, {args.cpu})
        except (AttributeError, OSError):
            pass
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db, root = _build_corpus(args.count, args.dim, args.seed)
    try:
        catalog = Catalog.from_store(db, table="docs", key="id", vector="emb")
        engine = Engine(db, catalog)
        results = []
        for name, sql in CASES:
            best_ms, median_ms, result = _timed_ms(
                lambda statement=sql: engine.execute(statement),
                args.trials,
            )
            results.append(
                {
                    "case": name,
                    "sql": sql,
                    "rows": len(result.rows),
                    "best_ms": best_ms,
                    "median_ms": median_ms,
                    "digest": _digest(result),
                }
            )
        return {
            "schema": SCHEMA,
            "corpus": {
                "count": args.count,
                "dim": args.dim,
                "trials": args.trials,
                "seed": args.seed,
                "payload": "tenant = t(index % 20); n = index % 1000; "
                "s = name(index % 1000:04d); score = float(index % 100)",
            },
            "results": results,
        }
    finally:
        db.readonly = True
        db.close()
        shutil.rmtree(root, ignore_errors=True)


def _run_worker(source: Path, args) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source)
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--count",
        str(args.count),
        "--dim",
        str(args.dim),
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
    candidate_source = (
        Path(args.candidate_source).resolve()
        if args.candidate_source
        else ROOT
    )
    rounds = []
    for round_index in range(args.rounds):
        order = [("baseline", baseline_source), ("candidate", candidate_source)]
        if round_index % 2:
            order.reverse()
        record = {"round": round_index + 1, "order": [item[0] for item in order]}
        for label, source in order:
            record[label] = _run_worker(source, args)
        rounds.append(record)

    summary = []
    for case_index, (name, sql) in enumerate(CASES):
        base_values = [
            record["baseline"]["results"][case_index]["best_ms"]
            for record in rounds
        ]
        cand_values = [
            record["candidate"]["results"][case_index]["best_ms"]
            for record in rounds
        ]
        ratios = [
            base / candidate
            for base, candidate in zip(base_values, cand_values)
            if candidate
        ]
        digests = {
            record["baseline"]["results"][case_index]["digest"]
            for record in rounds
        } | {
            record["candidate"]["results"][case_index]["digest"]
            for record in rounds
        }
        summary.append(
            {
                "case": name,
                "sql": sql,
                "baseline_ms": [round(value, 4) for value in base_values],
                "candidate_ms": [round(value, 4) for value in cand_values],
                "baseline_median_ms": round(statistics.median(base_values), 4),
                "candidate_median_ms": round(statistics.median(cand_values), 4),
                "speedup_median": round(statistics.median(ratios), 4),
                "speedup_min": round(min(ratios), 4),
                "speedup_max": round(max(ratios), 4),
                "digest_match": len(digests) == 1,
                "digest": rounds[0]["baseline"]["results"][case_index]["digest"],
                "rows": rounds[0]["baseline"]["results"][case_index]["rows"],
            }
        )

    return {
        "schema": ALTERNATING_SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "corpus": rounds[0]["baseline"]["corpus"],
        "measurement": {
            "rounds": args.rounds,
            "cpu": args.cpu,
            "platform": platform.platform(),
            "python": platform.python_version(),
            "candidate_source": str(candidate_source),
            "baseline_source": str(baseline_source),
        },
        "results": summary,
        "rounds": rounds,
    }


def _parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--dim", type=int, default=8)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--cpu", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--alternating-median", action="store_true")
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--candidate-source", default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    if args.count <= 0 or args.dim <= 0:
        raise SystemExit("count and dim must be positive")
    if args.trials <= 0 or args.rounds <= 0:
        raise SystemExit("trials and rounds must be positive")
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
