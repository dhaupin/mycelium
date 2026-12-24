"""Literal SQL against parameterized SQL, on mycelium and sqlite3.

Most hand-written SQL puts its values inline, so every statement has different
text. A parser keyed on the exact text can never hit, and the engine pays a full
tokenize and parse per statement. This harness measures that cost: the same
workload runs once with values in the text and once with bound parameters.

    python -m experiments.sql_statement_shape --rows 50000 --queries 200
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import tempfile
import time

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

SCHEMA = (
    "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
    "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
)
COLUMNS = "id, category, price, qty, name"
PARAM_INSERT = f"INSERT INTO items ({COLUMNS}) VALUES (?, ?, ?, ?, ?)"
PARAM_GET = "SELECT id, name, price FROM items WHERE id = ?"
PARAM_COUNT = "SELECT count(*) FROM items WHERE category = ? AND qty > ?"


def _values(index: int) -> tuple:
    return (
        index,
        f"cat-{index % 20:02d}",
        float(index % 1000) + 0.5,
        index % 100,
        f"item-{index:07d}",
    )


def _literal_insert(index: int) -> str:
    key, category, price, qty, name = _values(index)
    return (
        f"INSERT INTO items ({COLUMNS}) VALUES "
        f"({key}, '{category}', {price}, {qty}, '{name}')"
    )


def _literal_get(index: int) -> str:
    return f"SELECT id, name, price FROM items WHERE id = {index}"


def _literal_count(category: str, qty: int) -> str:
    return (
        "SELECT count(*) FROM items WHERE category = "
        f"'{category}' AND qty > {qty}"
    )


class Mycelium:
    name = "mycelium"

    def __init__(self, path):
        self.db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        self.engine = Engine(self.db, Catalog.from_store(self.db), dialect="sqlite")
        self.engine.execute(SCHEMA)

    def run(self, sql, params=None):
        return self.engine.execute(sql, params=params).rows

    def load(self, rows, literal: bool):
        self.engine.execute("BEGIN")
        for index in range(rows):
            if literal:
                self.engine.execute(_literal_insert(index))
            else:
                self.engine.execute(PARAM_INSERT, _values(index))
        self.engine.execute("COMMIT")

    def close(self):
        self.db.close()


class Sqlite:
    name = "sqlite"

    def __init__(self, path):
        self.conn = sqlite3.connect(path, isolation_level=None)
        self.conn.execute(SCHEMA)

    def run(self, sql, params=None):
        return self.conn.execute(sql, params or ()).fetchall()

    def load(self, rows, literal: bool):
        self.conn.execute("BEGIN")
        for index in range(rows):
            if literal:
                self.conn.execute(_literal_insert(index))
            else:
                self.conn.execute(PARAM_INSERT, _values(index))
        self.conn.execute("COMMIT")

    def close(self):
        self.conn.close()


def _p50(latencies):
    ordered = sorted(latencies)
    return ordered[len(ordered) // 2]


def _timed(run, repeats):
    """Return the median per-query milliseconds over ``repeats`` rounds."""
    per_query = []
    for _ in range(repeats):
        started = time.perf_counter()
        queries = run()
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        per_query.append(elapsed_ms / queries)
    return _p50(per_query)


def measure(factory, path, rows, queries, literal: bool) -> dict:
    store = factory(path)
    try:
        started = time.perf_counter()
        store.load(rows, literal)
        load_s = time.perf_counter() - started
        if literal:
            get = lambda index: store.run(_literal_get(index))
            count = lambda index: store.run(
                _literal_count(f"cat-{index % 20:02d}", index % 100)
            )
        else:
            get = lambda index: store.run(PARAM_GET, (index,))
            count = lambda index: store.run(
                PARAM_COUNT, (f"cat-{index % 20:02d}", index % 100)
            )
        # The first filtered count on a freshly loaded store is the one that
        # decides whether the payload index ever gets built.
        started = time.perf_counter()
        count(0)
        cold_us = round((time.perf_counter() - started) * 1e6, 2)
        for index in range(5):
            get(index)
            count(index)
        keys = [index * 7919 % rows for index in range(queries)]

        def run_all(fn):
            for key in keys:
                fn(key)
            return len(keys)

        get_ms = _timed(lambda: run_all(get), 5)
        count_ms = _timed(lambda: run_all(count), 5)
        return {
            "load_rows_per_s": round(rows / load_s, 1),
            "cold_filtered_count_us": cold_us,
            "point_get_us": round(get_ms * 1000.0, 2),
            "filtered_count_us": round(count_ms * 1000.0, 2),
        }
    finally:
        store.close()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=50_000)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--out", default=None)
    args = parser.parse_args(argv)

    workdir = tempfile.mkdtemp(prefix="mycelium-statement-shape-")
    cases = {}
    try:
        for literal in (True, False):
            style = "literal" if literal else "parameterized"
            for factory, filename in (
                (Mycelium, "shape.mycdb"),
                (Sqlite, "shape.sqlite"),
            ):
                case_dir = os.path.join(workdir, f"{factory.name}-{style}")
                os.makedirs(case_dir, exist_ok=True)
                cases.setdefault(style, {})[factory.name] = measure(
                    factory,
                    os.path.join(case_dir, filename),
                    args.rows,
                    args.queries,
                    literal,
                )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    receipt = {
        "format": "mycelium-sql-statement-shape@1",
        "rows": args.rows,
        "queries": args.queries,
        "cases": cases,
    }
    print(
        f"{'style':14s} {'engine':9s} {'load rows/s':>12s} {'point get us':>13s} "
        f"{'cold count us':>14s} {'count us':>10s}"
    )
    for style, engines in cases.items():
        for name, row in engines.items():
            print(
                f"{style:14s} {name:9s} {row['load_rows_per_s']:12.1f} "
                f"{row['point_get_us']:13.2f} "
                f"{row['cold_filtered_count_us']:14.2f} "
                f"{row['filtered_count_us']:10.2f}"
            )
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(receipt, handle, indent=2, sort_keys=True)
            handle.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
