"""Measure the payload-index count and bulk-merge wins.

Three cases run in each worker:

- ``sql_count_ne``: 50,000 SQL rows, ``WHERE bucket <> 'b1'``.
- ``delta_merge``: one 5,000-row ``PayloadIndex.replace_many_delta`` call.
- ``bulk_update``: a 5,000-row SQL ``UPDATE notes SET n = n + 1`` statement.

The alternating mode builds or reuses the two source trees in subprocesses so
the baseline and candidate never share imported modules.

    PYTHONPATH=. python3 experiments/payload_index_wins_speed.py \\
        --trials 5 --rounds 3 \\
        --baseline-source /tmp/index-wins-base --candidate-source . \\
        --out /tmp/index_wins_speed.json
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
SCHEMA = "mycelium-payload-index-wins-speed@1"
ALTERNATING_SCHEMA = "mycelium-payload-index-wins-alternating@1"
CASE_NAMES = ("sql_count_ne", "delta_merge", "bulk_update")
ROWS = 5_000
COUNT_ROWS = 50_000


def _samples_ms(function, trials: int):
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
    return samples, result


def _case_sql_count_ne(trials: int):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    directory = tempfile.mkdtemp(prefix="mycelium-count-ne-")
    try:
        db = MyceliumDB.open(
            Path(directory) / "count.npz",
            dim=2,
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        keys = [f"k{number:05d}" for number in range(COUNT_ROWS)]
        payloads = [{"bucket": f"b{number % 50}"} for number in range(COUNT_ROWS)]
        db.put_many(keys, [[1.0, 0.0]] * COUNT_ROWS, payloads)
        db.build_payload_index()
        catalog = Catalog.from_store(
            db,
            table="docs",
            key="id",
            vector=None,
            schema_path=Path(directory) / "schema.json",
        )
        engine = Engine(db, catalog, dialect="postgres")
        sql = "SELECT count(*) FROM docs WHERE bucket <> 'b1'"

        def run():
            return engine.execute(sql).rows

        samples, rows = _samples_ms(run, trials)
        digest = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()
        db.close()
        return {
            "samples_ms": [round(value, 4) for value in samples],
            "median_ms": round(statistics.median(samples), 4),
            "best_ms": round(min(samples), 4),
            "digest": digest,
        }
    finally:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)


def _case_delta_merge(trials: int):
    from mycelium.payload_index import PayloadIndex

    keys = [f"k{number:05d}" for number in range(ROWS)]
    rows = [{"n": number, "s": f"s{number % 97}"} for number in range(ROWS)]
    changes = [
        (
            key,
            {"n": number, "s": payload["s"]},
            {"n": number + 1, "s": payload["s"]},
            ("n",),
        )
        for number, (key, payload) in enumerate(zip(keys, rows))
    ]
    pairs = [(PayloadIndex(keys, rows), changes) for _ in range(max(5, trials))]

    samples = []
    # Each pair is used once: measuring a fresh 5,000-row delta is the operation
    # the bulk update path pays.
    digest = None
    for index, items in pairs:
        t0 = time.process_time()
        index.replace_many_delta(items)
        samples.append((time.process_time() - t0) * 1000.0)
        if digest is None:
            digest = hashlib.sha256(
                repr((index.stats(), index._ordered)).encode("utf-8")
            ).hexdigest()
    return {
        "samples_ms": [round(value, 4) for value in samples],
        "median_ms": round(statistics.median(samples), 4),
        "best_ms": round(min(samples), 4),
        "digest": digest,
    }


def _case_bulk_update(trials: int):
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    directory = tempfile.mkdtemp(prefix="mycelium-bulk-update-")
    try:
        db = MyceliumDB.open(
            Path(directory) / "bulk.npz",
            dim=4,
            compact=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        catalog = Catalog.from_store(
            db,
            table="records",
            key="id",
            vector=None,
            schema_path=Path(directory) / "schema.json",
        )
        engine = Engine(db, catalog, dialect="sqlite")
        engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER, s TEXT)")
        for number in range(ROWS):
            engine.execute(
                "INSERT INTO notes (id, n, s) VALUES (?, ?, ?)",
                [f"k{number:05d}", number, f"s{number % 97}"],
            )
        db.flush()
        db.build_payload_index()
        db.flush()

        def run():
            engine.execute("UPDATE notes SET n = n + 1")
            return engine.execute(
                "SELECT count(*), sum(n) FROM notes"
            ).rows

        samples, rows = _samples_ms(run, trials)
        digest = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()
        db.close()
        return {
            "samples_ms": [round(value, 4) for value in samples],
            "median_ms": round(statistics.median(samples), 4),
            "best_ms": round(min(samples), 4),
            "digest": digest,
        }
    finally:
        import shutil

        shutil.rmtree(directory, ignore_errors=True)


def _run_worker(trials: int) -> dict:
    cases = {
        "sql_count_ne": _case_sql_count_ne(trials),
        "delta_merge": _case_delta_merge(trials),
        "bulk_update": _case_bulk_update(trials),
    }
    return {"schema": SCHEMA, "trials": trials, "cases": cases}


def _run_subprocess(source: Path, trials: int) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(source)
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--trials",
        str(trials),
    ]
    completed = subprocess.run(
        command,
        env=env,
        cwd=str(source),
        capture_output=True,
        text=True,
        check=False,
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
            record[label] = _run_subprocess(source, args.trials)
        rounds.append(record)

    summary = []
    for name in CASE_NAMES:
        base_values = [
            record["baseline"]["cases"][name]["median_ms"] for record in rounds
        ]
        cand_values = [
            record["candidate"]["cases"][name]["median_ms"] for record in rounds
        ]
        base_best = [
            record["baseline"]["cases"][name]["best_ms"] for record in rounds
        ]
        cand_best = [
            record["candidate"]["cases"][name]["best_ms"] for record in rounds
        ]
        ratios = [
            base / candidate
            for base, candidate in zip(base_best, cand_best)
            if candidate
        ]
        digests = {
            record["baseline"]["cases"][name]["digest"] for record in rounds
        } | {
            record["candidate"]["cases"][name]["digest"] for record in rounds
        }
        summary.append(
            {
                "case": name,
                "baseline_median_ms": [round(value, 4) for value in base_values],
                "candidate_median_ms": [round(value, 4) for value in cand_values],
                "baseline_best_ms": [round(value, 4) for value in base_best],
                "candidate_best_ms": [round(value, 4) for value in cand_best],
                "baseline_median_of_medians_ms": round(
                    statistics.median(base_values), 4
                ),
                "candidate_median_of_medians_ms": round(
                    statistics.median(cand_values), 4
                ),
                "baseline_median_of_bests_ms": round(
                    statistics.median(base_best), 4
                ),
                "candidate_median_of_bests_ms": round(
                    statistics.median(cand_best), 4
                ),
                "speedup_median": round(statistics.median(ratios), 4),
                "digest_match": len(digests) == 1,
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
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--baseline-source", default=None)
    parser.add_argument("--candidate-source", default=None)
    parser.add_argument("--out", type=Path, default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = _parse_args(argv)
    if args.trials <= 0 or args.rounds <= 0:
        raise SystemExit("trials and rounds must be positive")
    if args.baseline_source:
        receipt = _alternating(args)
    else:
        receipt = _run_worker(args.trials)
    text = json.dumps(receipt, indent=2) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
