"""Measure real SQL range counts and an ordered range scan end to end.

The 50,000-row table holds unique ``n`` values, repeating ``m`` values, and
repeating ``name<number>`` strings. The range predicates cover about 10% of the
rows and use the SQL ``$and`` shape. Run the same script with ``PYTHONPATH``
pointing at a baseline tree and at this tree to compare. Each case is warmed
once, then timed over ``--repeats`` CPU trials; every result is hashed.

    PYTHONPATH=/tmp/range-e2e-base python3 experiments/sql_range_candidates_e2e_speed.py \
        --count 50000 --repeats 7 --out /tmp/range-e2e-base.json
    PYTHONPATH=. python3 experiments/sql_range_candidates_e2e_speed.py \
        --count 50000 --repeats 7 --out /tmp/range-e2e-candidate.json
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import shutil
import statistics
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def cases(count: int):
    return (
        (
            "sql_range_count_n_and",
            "sql",
            f"SELECT count(*) FROM t WHERE n >= {count - 5000} AND n < {count}",
        ),
        (
            "sql_range_count_n_and_ne",
            "sql",
            f"SELECT count(*) FROM t WHERE n >= {count - 5000} "
            f"AND n < {count} AND n <> {count - 2500}",
        ),
        (
            "sql_range_count_m_and",
            "sql",
            "SELECT count(*) FROM t WHERE m >= 500 AND m < 600",
        ),
        (
            "sql_range_count_s_and",
            "sql",
            "SELECT count(*) FROM t WHERE s >= 'name0500' AND s < 'name0600'",
        ),
        (
            "sql_range_scan_order_m",
            "sql",
            "SELECT id, n, m FROM t WHERE m >= 500 AND m < 600 "
            "ORDER BY n LIMIT 10",
        ),
        (
            "sql_range_scan_key_control",
            "sql",
            "SELECT id, n, m FROM t WHERE m >= 500 AND m < 600 "
            "ORDER BY id LIMIT 10",
        ),
    )


def digest(rows) -> str:
    text = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=list)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build(path: Path, count: int) -> MyceliumDB:
    db = MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    keys = [f"k{index:05d}" for index in range(count)]
    vectors = [[0.0, 0.0]] * count
    payloads = [
        {
            "n": index,
            "m": index % 1000,
            "s": f"name{index % 1000:04d}",
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return db


def timed(function, repeats: int):
    function()
    samples = []
    result = None
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            started = time.process_time()
            result = function()
            samples.append((time.process_time() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="sql-range-candidates-e2e-"))
    rows = []
    try:
        db = build(root / "db.npz", args.count)
        try:
            engine = Engine(
                db,
                Catalog.from_store(db, table="t", key="id", vector=None),
                dialect="postgres",
            )
            for name, kind, sql in cases(args.count):
                best_ms, median_ms, fetched = timed(
                    lambda sql=sql: [
                        [value for value in row]
                        for row in engine.execute(sql).rows
                    ],
                    args.repeats,
                )
                rows.append(
                    {
                        "case": name,
                        "kind": kind,
                        "sql": sql,
                        "rows": len(fetched),
                        "best_ms": best_ms,
                        "median_ms": median_ms,
                        "digest": digest(fetched),
                    }
                )
                print(
                    f"{name:28s} best {best_ms:9.4f} ms  "
                    f"median {median_ms:9.4f} ms  rows {len(fetched)}"
                )
        finally:
            db.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "schema": "mycelium-sql-range-candidates-e2e-speed@1",
        "corpus": {"count": args.count, "repeats": args.repeats},
        "results": rows,
    }
    if args.out:
        output = Path(args.out)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
