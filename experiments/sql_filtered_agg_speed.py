"""Measure filtered single-table aggregates and prefixed group-bys in SQL.

The embedded SQLite-dialect session declares a prefixed ``items`` table with
50,000 rows, then times filtered aggregate and group-by queries. Each case is
warmed once and timed over ``--repeats`` CPU trials; answers are normalized to
six decimals for a cross-run digest.

    PYTHONPATH=/tmp/engine-wins-base python3 experiments/sql_filtered_agg_speed.py \
        --count 50000 --repeats 7 --out /tmp/sql-agg-base.json
    PYTHONPATH=. python3 experiments/sql_filtered_agg_speed.py \
        --count 50000 --repeats 7 --out /tmp/sql-agg-candidate.json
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
from decimal import Decimal
from pathlib import Path

import numpy as np

from mycelium_ext.connectors import get_connector


def cases():
    return (
        (
            "cross_field_count",
            "SELECT count(*) FROM items WHERE category = ? AND qty > ?",
            ("cat-01", 50),
        ),
        (
            "filter_agg_float",
            "SELECT count(*), sum(qty), avg(price) FROM items "
            "WHERE category = ? AND qty > ?",
            ("cat-01", 50),
        ),
        (
            "filter_agg_float_wide",
            "SELECT count(*), sum(qty), avg(price) FROM items "
            "WHERE category = ? AND qty > ?",
            ("cat-01", 10),
        ),
        (
            "filter_agg_int_pref",
            "SELECT count(*), sum(qty), avg(qty), min(qty), max(qty) "
            "FROM items WHERE category = ? AND qty > ?",
            ("cat-01", 50),
        ),
        (
            "filter_agg_empty",
            "SELECT count(*), sum(qty), avg(price) FROM items "
            "WHERE category = ? AND qty > ?",
            ("cat-01", 1000),
        ),
        (
            "group_by_float",
            "SELECT category, count(*), sum(qty), avg(price) FROM items "
            "WHERE qty > ? GROUP BY category ORDER BY category",
            (50,),
        ),
        (
            "group_by_float_wide",
            "SELECT category, count(*), sum(qty), avg(price) FROM items "
            "WHERE qty > ? GROUP BY category ORDER BY category",
            (10,),
        ),
        (
            "group_by_int",
            "SELECT category, count(*), sum(qty), avg(qty) FROM items "
            "WHERE qty > ? GROUP BY category ORDER BY category",
            (50,),
        ),
        (
            "group_by_int_having",
            "SELECT category, count(*), sum(qty), avg(qty) FROM items "
            "WHERE qty > ? GROUP BY category HAVING count(*) > ? "
            "ORDER BY category",
            (50, 500),
        ),
    )


def normalize(value):
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float):
        return round(value, 6)
    if isinstance(value, (int, str)):
        return value
    return str(value)


def digest(rows) -> str:
    payload = json.dumps(
        [[normalize(value) for value in row] for row in rows],
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build(path: Path, count: int):
    rng = np.random.default_rng(7)
    categories = rng.integers(0, 20, size=count)
    prices = np.round(rng.uniform(0.0, 1000.0, size=count), 2)
    quantities = rng.integers(0, 100, size=count)
    session = get_connector("embedded").connect(path, dim=2)
    session.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "category TEXT NOT NULL, price REAL NOT NULL, qty INTEGER NOT NULL, "
        "name TEXT NOT NULL)"
    )
    insert = (
        "INSERT INTO items (id, category, price, qty, name) "
        "VALUES (?, ?, ?, ?, ?)"
    )
    session.execute("BEGIN")
    for index in range(count):
        session.execute(
            insert,
            [
                index,
                f"cat-{int(categories[index]):02d}",
                float(prices[index]),
                int(quantities[index]),
                f"item-{index:07d}",
            ],
        )
    session.execute("COMMIT")
    session.execute("CREATE INDEX items_price_idx ON items (price)")
    session.execute("CREATE INDEX items_category_idx ON items (category)")
    return session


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
    root = Path(tempfile.mkdtemp(prefix="sql-filtered-agg-"))
    rows = []
    try:
        session = build(root / "db.npz", args.count)
        try:
            for name, sql, params in cases():
                best_ms, median_ms, fetched = timed(
                    lambda sql=sql, params=params: [
                        [value for value in row]
                        for row in session.query(sql, params=list(params)).rows
                    ],
                    args.repeats,
                )
                rows.append(
                    {
                        "case": name,
                        "sql": sql,
                        "params": list(params),
                        "rows": len(fetched),
                        "digest": digest(fetched),
                        "best_ms": best_ms,
                        "median_ms": median_ms,
                        "sample": [
                            [normalize(value) for value in row]
                            for row in fetched[:3]
                        ],
                    }
                )
                print(
                    f"{name:26s} best {best_ms:9.4f} ms  "
                    f"median {median_ms:9.4f} ms  rows {len(fetched)}"
                )
        finally:
            session.close()
    finally:
        shutil.rmtree(root, ignore_errors=True)
    report = {
        "schema": "mycelium-sql-filtered-aggregate-speed@1",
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
