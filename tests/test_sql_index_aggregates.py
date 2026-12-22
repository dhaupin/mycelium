"""Filtered aggregates answered from the payload index.

A table declared with ``CREATE TABLE`` stores its rows under a key prefix, so
every posting in the index belongs to some table. These cases pin the two
shapes that now read the index instead of the store: a ``GROUP BY`` whose
filter has an exact plan, and a ``count``/``sum`` answered from postings. Each
one is compared with the row path it replaced.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

ROWS = 40

STATEMENTS = (
    "SELECT category, count(*), sum(qty) FROM items WHERE qty > 5 GROUP BY category ORDER BY category",
    "SELECT category, count(*), sum(qty) FROM items WHERE category = 'c1' GROUP BY category",
    "SELECT category, count(*), sum(qty) FROM items WHERE qty > 5 AND category = 'c2' GROUP BY category",
    "SELECT count(*), sum(qty) FROM items WHERE category = 'c1'",
    "SELECT count(*), sum(qty), min(qty), max(qty) FROM items WHERE qty > 5",
    "SELECT count(*) FROM items WHERE category = 'c1'",
    "SELECT count(*) FROM items",
)


def build(path):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    catalog = Catalog.from_store(db, table="documents", key="id", vector="v")
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
        "qty INTEGER NOT NULL)"
    )
    engine.execute(
        "CREATE TABLE other (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
        "qty INTEGER NOT NULL)"
    )
    for number in range(ROWS):
        category = f"c{number % 3}"
        engine.execute(
            "INSERT INTO items (id, category, qty) VALUES (?, ?, ?)",
            (number + 1, category, number),
        )
        engine.execute(
            "INSERT INTO other (id, category, qty) VALUES (?, ?, ?)",
            (number + 1, "c0", 1000 + number),
        )
    db.build_payload_index()
    return db, engine


def answer(engine, sql):
    return [tuple(row) for row in engine.execute(sql).rows]


def row_answer(engine, sql):
    engine._index_counts = lambda *args, **kwargs: None
    engine._fast_group_aggregate = lambda *args, **kwargs: None
    return [tuple(row) for row in engine.execute(sql).rows]


@pytest.mark.parametrize("sql", STATEMENTS)
def test_the_index_answer_matches_the_row_path(tmp_path, sql):
    db, engine = build(tmp_path / "index.npz")
    try:
        assert answer(engine, sql) == row_answer(engine, sql)
    finally:
        db.close()


def test_the_other_table_never_leaks_in(tmp_path):
    db, engine = build(tmp_path / "tables.npz")
    try:
        rows = answer(
            engine,
            "SELECT count(*), sum(qty) FROM items WHERE category = 'c0'",
        )
        expected = [number for number in range(ROWS) if number % 3 == 0]
        assert rows[0][0] == len(expected)
        assert rows[0][1] == sum(expected)
        grouped = answer(
            engine,
            "SELECT category, count(*) FROM items WHERE qty > 5 "
            "GROUP BY category ORDER BY category",
        )
        assert sum(row[1] for row in grouped) == ROWS - 6
    finally:
        db.close()


def test_field_kinds_stay_current(tmp_path):
    db, engine = build(tmp_path / "kinds.npz")
    try:
        index = db.store._payload_index
        assert index.field_kinds("qty") == {"number"}
        assert index.field_kinds("category") == {"string"}
        db.put("items\x1fextra", [1, 0, 0, 0], {"qty": 7, "flag": True})
        assert index.field_kinds("flag") == {"bool"}
        db.delete("items\x1fextra")
        assert index.field_kinds("flag") == set()
    finally:
        db.close()
