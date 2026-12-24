"""Measure the column-view join aggregate against the row join path.

The same shapes run twice on one store: once with
``Engine._column_join_aggregate`` answering from payload columns, and once
with it disabled so the row path answers. Every result is hashed, so a fast
path that answers differently fails instead of winning.

Run from the repository root:
    python -m experiments.sql_join_columns
    python -m experiments.sql_join_columns --rows 100000 --queries 40 \
        --out labs/data/sql_join_columns.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from experiments.sql_1v1 import category_name, digest, stats

SHAPES = (
    (
        "join_group_filtered",
        "SELECT i.category, d.label, count(*), sum(i.qty), "
        "sum(i.price * d.weight) FROM items i JOIN dim d "
        "ON i.category = d.category WHERE i.category = ? "
        "GROUP BY i.category, d.label",
        "category",
    ),
    (
        "join_group_all",
        "SELECT i.category, d.label, count(*), sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category, d.label",
        None,
    ),
    (
        "join_group_product",
        "SELECT i.category, count(*), sum(i.price * d.weight), "
        "avg(i.price) FROM items i JOIN dim d ON i.category = d.category "
        "GROUP BY i.category",
        None,
    ),
    (
        "join_group_right_filter",
        "SELECT i.category, count(*), sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category WHERE d.weight >= 2.5 "
        "GROUP BY i.category",
        None,
    ),
    (
        "join_ungrouped",
        "SELECT count(*), sum(i.qty), sum(i.price * d.weight) FROM items i "
        "JOIN dim d ON i.category = d.category",
        None,
    ),
)


def _engine(path: Path, rows: int, categories: int, seed: int = 7):
    for suffix in ("", ".wal", ".lock"):
        Path(str(path) + suffix).unlink(missing_ok=True)
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
        "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
    )
    engine.execute(
        "CREATE TABLE dim (category TEXT PRIMARY KEY, label TEXT NOT NULL, "
        "weight REAL NOT NULL)"
    )
    rng = np.random.default_rng(seed)
    categories_of = rng.integers(0, categories, size=rows)
    prices = np.round(rng.uniform(0.0, 1000.0, size=rows), 2)
    qty = rng.integers(0, 100, size=rows)
    engine.execute("BEGIN")
    for index in range(rows):
        engine.execute(
            "INSERT INTO items (id, category, price, qty, name) VALUES "
            f"({index}, '{category_name(int(categories_of[index]))}', "
            f"{float(prices[index])}, {int(qty[index])}, 'item-{index:07d}')"
        )
    engine.execute("COMMIT")
    for index in range(categories):
        engine.execute(
            "INSERT INTO dim (category, label, weight) VALUES "
            f"('{category_name(index)}', 'label-{index:02d}', "
            f"{round(1.0 + index * 0.25, 2)})"
        )
    return db, engine


def _timed(engine, sql, params, repeats: int):
    latencies = []
    rows = []
    for _ in range(repeats):
        started = time.perf_counter()
        rows = [tuple(row) for row in engine.execute(sql, params=params).rows]
        latencies.append((time.perf_counter() - started) * 1000.0)
    return latencies, rows


def _same(left, right) -> bool:
    """Compare two result sets, ignoring row order and float noise.

    A group by without ORDER BY has no defined row order, and a float sum
    depends on the order the engine adds in, so neither is a wrong answer.
    """
    def close(a, b):
        if isinstance(a, float) or isinstance(b, float):
            if a is None or b is None:
                return a is b
            return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-6)
        return a == b

    if len(left) != len(right):
        return False
    left = sorted(left, key=repr)
    right = sorted(right, key=repr)
    return all(
        len(a) == len(b) and all(close(x, y) for x, y in zip(a, b))
        for a, b in zip(left, right)
    )


def run(rows: int = 100_000, categories: int = 20, queries: int = 40) -> dict:
    workdir = Path(tempfile.mkdtemp(prefix="mycelium-join-columns-"))
    db, engine = _engine(workdir / "bench.myc", rows, categories)
    try:
        cases = []
        for name, sql, param_kind in SHAPES:
            params = (
                (category_name(1),) if param_kind == "category" else None
            )
            engine.execute(sql, params=params)  # warm both paths
            original = Engine._column_join_aggregate
            Engine._column_join_aggregate = lambda *args, **kwargs: None
            try:
                row_latencies, row_rows = _timed(engine, sql, params, queries)
            finally:
                Engine._column_join_aggregate = original
            column_latencies, column_rows = _timed(
                engine, sql, params, queries
            )
            cases.append(
                {
                    "name": name,
                    "sql": sql,
                    "row_path": stats(row_latencies),
                    "column_path": stats(column_latencies),
                    "speedup": round(
                        stats(row_latencies)["p50_ms"]
                        / max(stats(column_latencies)["p50_ms"], 1e-9),
                        2,
                    ),
                    "exact_match": digest(row_rows) == digest(column_rows),
                    "value_match": _same(row_rows, column_rows),
                }
            )
    finally:
        db.close()
        shutil.rmtree(workdir, ignore_errors=True)
    return {
        "format": "mycelium-sql-join-columns@1",
        "rows": rows,
        "categories": categories,
        "queries": queries,
        "hardware": {
            "cpu_count": os.cpu_count(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "numpy": np.__version__,
        },
        "cases": cases,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--categories", type=int, default=20)
    parser.add_argument("--queries", type=int, default=40)
    parser.add_argument("--out")
    args = parser.parse_args()
    receipt = run(args.rows, args.categories, args.queries)
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(
        f"{'case':24s} {'row p50':>10s} {'column p50':>11s} {'speedup':>8s}  values"
    )
    for case in receipt["cases"]:
        print(
            f"{case['name']:24s} {case['row_path']['p50_ms']:10.3f} "
            f"{case['column_path']['p50_ms']:11.3f} {case['speedup']:7.1f}x  "
            f"{'match' if case['value_match'] else 'MISMATCH'}"
            f"{'' if case['exact_match'] else ' (float noise)'}"
        )
    return 0 if all(case["value_match"] for case in receipt["cases"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
