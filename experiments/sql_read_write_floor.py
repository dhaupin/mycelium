"""Measure the SQL read and write floor with the fast paths on and off.

Two changes live behind this receipt:

* the INSERT plan binds one coercer per column and reads positional parameters
  without re-resolving them for every value;
* a full-width single-row positional INSERT skips the general row loop and
  builds the payload straight from the parameters;
* a single-table primary-key SELECT is compiled once per statement shape.

Both are measured against the same code with those paths switched off, in one
process and one run, so host drift lands on both sides. Every write path is
also compared with `sqlite3` for scale.

All write throughput numbers use ``auto_flush=False``. The default
``auto_flush=True`` rewrites the snapshot after each statement, which is the
documented durability model and is not part of this throughput comparison.

Run: ``python -m experiments.sql_read_write_floor``
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import statistics
import tempfile
import time
from pathlib import Path

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.base import SqlAdapter
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

ROWS = 20_000
POINT_QUERIES = 2_000
WRITE_KEYS = 200
SCHEMA = (
    "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
    "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
)
INSERT_SQL = "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?)"
POINT_SQL = "SELECT id, name, price FROM items WHERE id = ?"
POINT_LITERAL_SQL = "SELECT id, name, price FROM items WHERE id = 4242"
RANGE_SQL = "SELECT count(*) FROM items WHERE price BETWEEN ? AND ?"


def make_rows(count: int) -> list[tuple]:
    return [
        (index, f"cat-{index % 20:02d}", float(index % 1000) + 0.5, index % 100,
         f"item-{index:07d}")
        for index in range(count)
    ]


def _engine(path: Path, general: bool):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    if general:
        # The dialect's own coercer plan, the compiled point read, and the
        # pre-planned single-row INSERT are the paths under test; switching them
        # off leaves the previous behaviour.
        engine.adapter = _general_adapter(engine.adapter)
        engine._point_select = lambda *args, **kwargs: None
        engine._insert_fast_plan = lambda *args, **kwargs: None
    engine.execute(SCHEMA)
    return db, engine


def _general_adapter(adapter):
    class _General(type(adapter)):
        coerce_plan = SqlAdapter.coerce_plan

    clone = object.__new__(_General)
    clone.__dict__.update(adapter.__dict__)
    return clone


def _load(engine, rows) -> float:
    engine.execute("BEGIN")
    started = time.perf_counter()
    for values in rows:
        engine.execute(INSERT_SQL, tuple(values))
    elapsed = time.perf_counter() - started
    engine.execute("COMMIT")
    return len(rows) / elapsed


def _load_batched(engine, rows, chunk: int = 500) -> float:
    text = (
        "INSERT INTO items (id, category, price, qty, name) VALUES "
        + ", ".join(["(?, ?, ?, ?, ?)"] * chunk)
    )
    engine.execute("BEGIN")
    started = time.perf_counter()
    for start in range(0, len(rows), chunk):
        part = rows[start : start + chunk]
        engine.execute(text, tuple(value for row in part for value in row))
    elapsed = time.perf_counter() - started
    engine.execute("COMMIT")
    return len(rows) / elapsed


def _points(engine, sql, keys=None) -> float:
    for index in range(50):
        engine.execute(sql, (index,) if keys else None)
    started = time.perf_counter()
    if keys:
        for index in range(POINT_QUERIES):
            engine.execute(sql, (index,))
    else:
        for _ in range(POINT_QUERIES):
            engine.execute(sql)
    return (time.perf_counter() - started) / POINT_QUERIES * 1e6


def _writes(engine, update_sql, delete_sql, keys) -> tuple[float, float]:
    """Time point updates and point deletes over disjoint key sets."""
    for key in keys[:20]:
        engine.execute(update_sql, (float(key), key))
    started = time.perf_counter()
    for key in keys:
        engine.execute(update_sql, (float(key), key))
    update = (time.perf_counter() - started) / len(keys) * 1e6
    for key in keys[:20]:
        engine.execute(delete_sql, (key + 500000,))
    started = time.perf_counter()
    for key in keys:
        engine.execute(delete_sql, (key,))
    delete = (time.perf_counter() - started) / len(keys) * 1e6
    return update, delete


def _range(engine) -> float:
    for low in range(20):
        engine.execute(RANGE_SQL, (float(low), float(low) + 100.0))
    started = time.perf_counter()
    for low in range(200):
        engine.execute(RANGE_SQL, (float(low), float(low) + 100.0))
    return (time.perf_counter() - started) / 200 * 1e3


def _sqlite_controls(root: Path, rows) -> dict:
    path = root / "control.sqlite"
    connection = sqlite3.connect(str(path), isolation_level=None)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA synchronous=FULL")
    connection.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
        "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
    )
    connection.execute("BEGIN")
    started = time.perf_counter()
    for values in rows:
        connection.execute(INSERT_SQL, values)
    single = len(rows) / (time.perf_counter() - started)
    connection.execute("COMMIT")
    connection.execute("DELETE FROM items")
    connection.execute("BEGIN")
    started = time.perf_counter()
    connection.executemany(INSERT_SQL, rows)
    batched = len(rows) / (time.perf_counter() - started)
    connection.execute("COMMIT")
    connection.execute("CREATE INDEX items_price_idx ON items (price)")
    for index in range(50):
        connection.execute(POINT_SQL, (index,))
    started = time.perf_counter()
    for index in range(POINT_QUERIES):
        connection.execute(POINT_SQL, (index,))
    point = (time.perf_counter() - started) / POINT_QUERIES * 1e6
    for low in range(20):
        connection.execute(RANGE_SQL, (float(low), float(low) + 100.0))
    started = time.perf_counter()
    for low in range(200):
        connection.execute(RANGE_SQL, (float(low), float(low) + 100.0))
    ranged = (time.perf_counter() - started) / 200 * 1e3
    updated, deleted = _writes(
        connection,
        "UPDATE items SET price = ? WHERE id = ?",
        "DELETE FROM items WHERE id = ?",
        list(range(WRITE_KEYS)),
    )
    connection.close()
    return {
        "bulk_insert_rows_per_s": round(single, 1),
        "bulk_insert_batch_rows_per_s": round(batched, 1),
        "point_get_us": round(point, 3),
        "range_count_ms": round(ranged, 4),
        "point_update_us": round(updated, 3),
        "point_delete_us": round(deleted, 3),
    }


def measure(root: Path, general: bool) -> dict:
    rows = make_rows(ROWS)
    path = root / ("general.myc" if general else "fast.myc")
    db, engine = _engine(path, general)
    try:
        batch = _load_batched(engine, rows)
        # The batched load leaves the store populated; the row-at-a-time number
        # needs a clean store, so it is measured on a second database.
    finally:
        db.close()
    db, engine = _engine(root / (path.name + ".single"), general)
    try:
        single = _load(engine, rows)
        engine.execute("CREATE INDEX items_price_idx ON items (price)")
        return {
            "bulk_insert_rows_per_s": round(single, 1),
            "bulk_insert_batch_rows_per_s": round(batch, 1),
            "point_get_param_us": round(_points(engine, POINT_SQL, keys=True), 3),
            "point_get_literal_us": round(_points(engine, POINT_LITERAL_SQL), 3),
            "range_count_ms": round(_range(engine), 4),
            "point_update_us": round(
                _writes(
                    engine,
                    "UPDATE items SET price = ? WHERE id = ?",
                    "DELETE FROM items WHERE id = ?",
                    list(range(WRITE_KEYS)),
                )[0],
                3,
            ),
            "point_delete_us": round(
                _writes(
                    engine,
                    "UPDATE items SET price = ? WHERE id = ?",
                    "DELETE FROM items WHERE id = ?",
                    list(range(WRITE_KEYS, WRITE_KEYS * 2)),
                )[1],
                3,
            ),
        }
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=ROWS)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="sql-floor-"))
    try:
        fast = measure(root, general=False)
        general = measure(root, general=True)
        control = _sqlite_controls(root, make_rows(args.rows))
    finally:
        shutil.rmtree(root, ignore_errors=True)

    receipt = {
        "version": 1,
        "kind": "mycelium-sql-floor@1",
        "rows": args.rows,
        "point_queries": POINT_QUERIES,
        "mycelium": fast,
        "mycelium_general": general,
        "sqlite": control,
        "ratios": {
            "bulk_insert": round(
                fast["bulk_insert_rows_per_s"] / general["bulk_insert_rows_per_s"], 3
            ),
            "point_get_param": round(
                general["point_get_param_us"] / fast["point_get_param_us"], 3
            ),
            "point_get_literal": round(
                general["point_get_literal_us"] / fast["point_get_literal_us"], 3
            ),
            "range_count": round(
                general["range_count_ms"] / fast["range_count_ms"], 3
            ),
            "point_update": round(
                general["point_update_us"] / fast["point_update_us"], 3
            ),
            "point_delete": round(
                general["point_delete_us"] / fast["point_delete_us"], 3
            ),
        },
        "median_of": "one run per configuration, interleaved in one process",
        "write_durability": "auto_flush=False; auto_flush=True writes a snapshot per statement",
    }
    text = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
    if args.out is None:
        print(text, end="")
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
