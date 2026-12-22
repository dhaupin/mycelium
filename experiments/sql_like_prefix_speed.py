"""Measure literal-prefix LIKE count and page speed on a 50k-row table.

The table has 50 distinct ``name<number>`` strings, so ``name1%`` names 11
values and 22% of the rows. Each query is warmed once, then timed over
``--repeats`` trials; every row result is hashed. Run the same script with
``PYTHONPATH`` pointing at a baseline tree and at this tree to compare.

    PYTHONPATH=/tmp/baseline python3 experiments/sql_like_prefix_speed.py \
        --count 50000 --out /tmp/like-base.json
    PYTHONPATH=. python3 experiments/sql_like_prefix_speed.py \
        --count 50000 --out /tmp/like-candidate.json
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

CASES = (
    ("like_prefix_count", "SELECT count(*) FROM t WHERE s LIKE 'name1%'"),
    (
        "like_prefix_ordered_page",
        "SELECT id, s FROM t WHERE s LIKE 'name1%' "
        "ORDER BY s LIMIT 3 OFFSET 2",
    ),
    (
        "like_prefix_scan_page",
        "SELECT id, s FROM t WHERE s LIKE 'name1%' LIMIT 3",
    ),
)


def digest(result) -> str:
    hasher = hashlib.sha256()
    hasher.update(
        json.dumps([column.name for column in result.columns]).encode("utf-8")
    )
    for row in result.rows:
        hasher.update(
            json.dumps(list(row), separators=(",", ":")).encode("utf-8")
        )
        hasher.update(b"\n")
    return hasher.hexdigest()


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
        {"s": f"name{index % 50}", "n": index % 1000}
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return db


def timed(engine, sql: str, repeats: int):
    result = engine.execute(sql)
    samples = []
    enabled = gc.isenabled()
    gc.disable()
    try:
        for _ in range(repeats):
            started = time.perf_counter()
            result = engine.execute(sql)
            samples.append((time.perf_counter() - started) * 1000.0)
    finally:
        if enabled:
            gc.enable()
    return round(min(samples), 4), round(statistics.median(samples), 4), result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=50_000)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)
    root = Path(tempfile.mkdtemp(prefix="sql-like-prefix-speed-"))
    try:
        db = build(root / "db.npz", args.count)
        try:
            engine = Engine(
                db,
                Catalog.from_store(db, table="t", key="id", vector=None),
                dialect="postgres",
            )
            rows = []
            for name, sql in CASES:
                best_ms, median_ms, result = timed(
                    engine, sql, args.repeats
                )
                rows.append(
                    {
                        "case": name,
                        "sql": sql,
                        "rows": len(result.rows),
                        "best_ms": best_ms,
                        "median_ms": median_ms,
                        "digest": digest(result),
                    }
                )
                print(
                    f"{name:24s} best {best_ms:9.4f} ms  "
                    f"median {median_ms:9.4f} ms  rows {len(result.rows)}"
                )
        finally:
            db.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "schema": "mycelium-sql-like-prefix-speed@1",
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
