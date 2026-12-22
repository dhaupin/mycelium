"""Measure filtered scan gating with bounded estimates instead of key sets.

A broad cross-field filter should walk key order until the page is full. The
estimate is an upper bound, so it can reject a broad filter without building
and sorting a candidate key set. This harness builds one deterministic 100k-row
corpus, times SQL and direct scan shapes, and compares baseline and candidate
source trees in alternating subprocesses. Every round records a SHA-256 digest
of the returned columns, keys, and payloads.

    PYTHONPATH=. python3 experiments/scan_filter_gate_speed.py \\
        --count 100000 --trials 3 --rounds 4 \\
        --baseline-source ../../all-wins --candidate-source . \\
        --out labs/data/scan_filter_gate_100k.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-scan-filter-gate-speed@1"
ALTERNATING_SCHEMA = "mycelium-scan-filter-gate-alternating@1"
OR_FILTER = {"$or": [{"n": {"$gt": 10}}, {"s": "s3"}]}
AND_BROAD_FILTER = {"$and": [{"n": {"$gt": 10}}, {"s": {"$ne": "s3"}}]}
AND_SELECTIVE_FILTER = {"$and": [{"n": 757}, {"s": "s3"}]}
CASE_NAMES = (
    "sql_or_broad_limit",
    "sql_and_broad_limit",
    "sql_and_selective_limit",
    "scan_or_limit",
    "scan_or_reverse_limit",
    "scan_and_broad_limit",
    "scan_and_selective_limit",
    "scan_view_or_prefix",
)


def _digest_rows(result) -> str:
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


def _digest_items(items) -> str:
    digest = hashlib.sha256()
    for item in items:
        digest.update(
            json.dumps(
                [item.key, item.payload],
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        )
        digest.update(b"\n")
    return digest.hexdigest()


def _timed_ms(function, trials: int):
    function()
    samples = []
    result = None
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
    return round(min(samples), 4), result


def _build_corpus(count: int):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    directory = tempfile.mkdtemp(prefix="mycelium-scan-filter-gate-")
    try:
        db = MyceliumDB.open(
            Path(directory) / "gate.npz",
            dim=8,
            compact=True,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        db.put_many(
            [f"k{number:07d}" for number in range(count)],
            [[float(number % 7)] + [0.0] * 7 for number in range(count)],
            [
                {"n": (number * 7919) % 1000, "s": f"s{number % 50}"}
                for number in range(count)
            ],
        )
        db.build_payload_index()
        catalog = Catalog.from_store(db, table="t", key="id", vector="v")
        engine = Engine(db, catalog, dialect="postgres")
        return db, directory, engine
    except BaseException:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)
        raise


def _run_cases(db, engine, trials: int, count: int) -> dict:
    def sql_case(sql):
        result = engine.execute(sql)
        return _digest_rows(result), len(result.rows)

    def item_case(page):
        return _digest_items(page.items), len(page.items)

    def view_case(view):
        keys = view.keys
        items = view.page(limit=len(keys)).items if keys else []
        return _digest_items(items), len(keys)

    functions = {
        CASE_NAMES[0]: lambda: sql_case(
            "SELECT id, n FROM t WHERE n > 10 OR s = 's3' LIMIT 5"
        ),
        CASE_NAMES[1]: lambda: sql_case(
            "SELECT id, n FROM t WHERE n > 10 AND s <> 's3' LIMIT 5"
        ),
        CASE_NAMES[2]: lambda: sql_case(
            "SELECT id, n FROM t WHERE n = 757 AND s = 's3' LIMIT 5"
        ),
        CASE_NAMES[3]: lambda: item_case(
            db.scan(where=OR_FILTER, limit=5)
        ),
        CASE_NAMES[4]: lambda: item_case(
            db.scan(where=OR_FILTER, limit=5, reverse=True)
        ),
        CASE_NAMES[5]: lambda: item_case(
            db.scan(where=AND_BROAD_FILTER, limit=5)
        ),
        CASE_NAMES[6]: lambda: item_case(
            db.scan(where=AND_SELECTIVE_FILTER, limit=5)
        ),
        CASE_NAMES[7]: lambda: view_case(
            db.scan_view(prefix="k0009", where=OR_FILTER)
        ),
    }
    results = []
    for name in CASE_NAMES:
        best_ms, payload = _timed_ms(functions[name], trials)
        results.append(
            {
                "case": name,
                "best_cpu_ms": best_ms,
                "rows": payload[1],
                "digest": payload[0],
            }
        )
    return {
        "schema": SCHEMA,
        "corpus": {"count": count, "trials": trials},
        "results": results,
    }


def _run_worker(source: Path, args) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source)
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--count",
        str(args.count),
        "--trials",
        str(args.trials),
    ]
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
    for index, name in enumerate(CASE_NAMES):
        base_values = [
            record["baseline"]["results"][index]["best_cpu_ms"]
            for record in rounds
        ]
        cand_values = [
            record["candidate"]["results"][index]["best_cpu_ms"]
            for record in rounds
        ]
        ratios = [
            base / candidate
            for base, candidate in zip(base_values, cand_values)
            if candidate
        ]
        digests = {
            record["baseline"]["results"][index]["digest"]
            for record in rounds
        } | {
            record["candidate"]["results"][index]["digest"]
            for record in rounds
        }
        summary.append(
            {
                "case": name,
                "baseline_cpu_ms": [round(value, 4) for value in base_values],
                "candidate_cpu_ms": [round(value, 4) for value in cand_values],
                "baseline_median_cpu_ms": round(
                    statistics.median(base_values), 4
                ),
                "candidate_median_cpu_ms": round(
                    statistics.median(cand_values), 4
                ),
                "speedup_median": round(statistics.median(ratios), 4),
                "digest_match": len(digests) == 1,
                "digest": rounds[0]["baseline"]["results"][index]["digest"],
                "rows": rounds[0]["baseline"]["results"][index]["rows"],
            }
        )
    return {
        "schema": ALTERNATING_SCHEMA,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "measurement": {
            "rounds": args.rounds,
            "trials": args.trials,
            "clock": "process_time",
            "platform": platform.platform(),
            "python": platform.python_version(),
            "baseline_source": str(baseline_source),
            "candidate_source": str(candidate_source),
        },
        "results": summary,
        "rounds": rounds,
    }


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=100_000)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--candidate-source", default=None)
    parser.add_argument("--out", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    if args.count <= 0 or args.trials <= 0 or args.rounds <= 0:
        raise SystemExit("count, trials, and rounds must be positive")
    if args.baseline_source:
        receipt = _alternating(args)
    else:
        db, directory, engine = _build_corpus(args.count)
        try:
            receipt = _run_cases(db, engine, args.trials, args.count)
        finally:
            db.close()
            import shutil

            shutil.rmtree(directory, ignore_errors=True)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
