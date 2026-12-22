"""Measure SQL key scans and point reads with and without payload copies.

The SQL executor still reaches the public ``db.scan()`` boundary for key-like
and key-prefix scans and the public ``db.get()`` boundary for single-key point
reads. Those boundaries deep-copy every returned payload. This harness builds
one deterministic 50k-row corpus with a single-key table and a composite-key
table, times those shapes plus a vector search, and compares baseline and
candidate source trees in alternating subprocesses. Every round records a
SHA-256 digest of all result columns and rows.

    PYTHONPATH=. python3 experiments/sql_read_refs_speed.py \\
        --count 50000 --rounds 6 --trials 3 --repeats 5 --cpu 0 \\
        --alternating-median --baseline-source ../read-refs-base \\
        --candidate-source . --out labs/data/sql_read_refs_50k.json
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
SCHEMA = "mycelium-sql-read-refs-speed@1"
ALTERNATING_SCHEMA = "mycelium-sql-read-refs-alternating@1"
CASE_NAMES = (
    "key_like_single_key",
    "key_like_composite",
    "key_prefix_composite",
    "single_key_point",
    "composite_key_point",
    "vector_search_rows",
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


def _short_sql(sql: str) -> str:
    if len(sql) <= 200:
        return sql
    return f"{sql[:160]}... ({len(sql)} chars)"


def _build_cases(count: int, dim: int) -> list[tuple[str, str]]:
    width = max(6, len(str(count - 1)))
    point_index = min(123, count - 1)
    point_key = f"k{point_index:0{width}d}"
    query_vector = json.dumps(
        [round(0.05 * (index + 1), 4) for index in range(dim)],
        separators=(",", ":"),
    )
    return [
        (
            CASE_NAMES[0],
            "SELECT id, n, s FROM docs WHERE id LIKE 'k001%'",
        ),
        (
            CASE_NAMES[1],
            "SELECT sku, region, name, qty FROM parts WHERE sku LIKE 's0%'",
        ),
        (
            CASE_NAMES[2],
            "SELECT sku, region, name, qty FROM parts WHERE sku = 's00'",
        ),
        (
            CASE_NAMES[3],
            f"SELECT id, n, s FROM docs WHERE id = '{point_key}'",
        ),
        (
            CASE_NAMES[4],
            "SELECT sku, region, name, qty FROM parts "
            "WHERE sku = 's00' AND region = 'r00000'",
        ),
        (
            CASE_NAMES[5],
            "SELECT id, n, s FROM docs "
            f"ORDER BY emb <-> '{query_vector}' LIMIT 1000",
        ),
    ]


def _timed_ms(function, trials: int, repeats: int = 1):
    function()
    cpu_samples = []
    wall_samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(trials):
            wall_started = time.perf_counter()
            cpu_started = time.process_time()
            for _ in range(repeats):
                result = function()
            cpu_elapsed = time.process_time() - cpu_started
            wall_elapsed = time.perf_counter() - wall_started
            cpu_samples.append(cpu_elapsed * 1000.0 / repeats)
            wall_samples.append(wall_elapsed * 1000.0 / repeats)
    finally:
        if enabled:
            gc.enable()
    return (
        round(min(cpu_samples), 4),
        round(statistics.median(cpu_samples), 4),
        round(min(wall_samples), 4),
        round(statistics.median(wall_samples), 4),
        result,
    )


def _build_corpus(count: int, dim: int, seed: int):
    import random

    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    root = tempfile.mkdtemp(prefix="mycelium-sql-read-refs-")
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
            catalog = Catalog.from_store(
                db, table="docs", key="id", vector="emb"
            )
            engine = Engine(db, catalog)
            engine.execute(
                "CREATE TABLE parts ("
                "sku TEXT, region TEXT, name TEXT, qty INTEGER, "
                "PRIMARY KEY (sku, region))"
            )
            table = engine.catalog.table("parts")
            part_keys = []
            part_payloads = []
            for index in range(count):
                sku = f"s{index % 50:02d}"
                region = f"r{index // 50:05d}"
                key = engine._storage_key(
                    table, engine._key_from_values(table, (sku, region))
                )
                part_keys.append(key)
                part_payloads.append(
                    {
                        "sku": sku,
                        "region": region,
                        "name": f"{sku}-{region}",
                        "qty": index % 100,
                    }
                )
            db.put_many(part_keys, vectors, part_payloads)
            del keys, part_keys, vectors, payloads, part_payloads
            return db, root, engine
        except BaseException:
            db.readonly = True
            db.close()
            raise
    except BaseException:
        shutil.rmtree(root, ignore_errors=True)
        raise


def _single_run(args) -> dict:
    if args.cpu is not None:
        try:
            os.sched_setaffinity(0, {args.cpu})
        except (AttributeError, OSError):
            pass
    db, root, engine = _build_corpus(args.count, args.dim, args.seed)
    try:
        results = []
        for name, sql in _build_cases(args.count, args.dim):
            (
                best_cpu_ms,
                median_cpu_ms,
                best_wall_ms,
                median_wall_ms,
                result,
            ) = _timed_ms(
                lambda statement=sql: engine.execute(statement),
                args.trials,
                args.repeats,
            )
            results.append(
                {
                    "case": name,
                    "sql": _short_sql(sql),
                    "sql_chars": len(sql),
                    "rows": len(result.rows),
                    "best_cpu_ms": best_cpu_ms,
                    "median_cpu_ms": median_cpu_ms,
                    "best_wall_ms": best_wall_ms,
                    "median_wall_ms": median_wall_ms,
                    "digest": _digest(result),
                }
            )
        return {
            "schema": SCHEMA,
            "corpus": {
                "count": args.count,
                "dim": args.dim,
                "trials": args.trials,
                "repeats": args.repeats,
                "seed": args.seed,
                "payload": "docs payload fields tenant, n, s, score; "
                "parts payload fields sku, region, name, qty",
                "probe_keys": "single-key and composite-key corpus",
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
        "--repeats",
        str(args.repeats),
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
    for case_index, name in enumerate(CASE_NAMES):
        base_values = [
            record["baseline"]["results"][case_index]["best_cpu_ms"]
            for record in rounds
        ]
        cand_values = [
            record["candidate"]["results"][case_index]["best_cpu_ms"]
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
                "sql": rounds[0]["baseline"]["results"][case_index]["sql"],
                "baseline_cpu_ms": [round(value, 4) for value in base_values],
                "candidate_cpu_ms": [round(value, 4) for value in cand_values],
                "baseline_median_cpu_ms": round(
                    statistics.median(base_values), 4
                ),
                "candidate_median_cpu_ms": round(
                    statistics.median(cand_values), 4
                ),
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
            "repeats": args.repeats,
            "clock": "process_time",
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
    parser.add_argument("--repeats", type=int, default=5)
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
    if args.trials <= 0 or args.rounds <= 0 or args.repeats <= 0:
        raise SystemExit("trials, repeats, and rounds must be positive")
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
