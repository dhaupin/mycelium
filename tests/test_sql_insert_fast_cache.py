"""The quick INSERT path keeps coercion, schema, and transaction semantics."""

from __future__ import annotations

import math

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

SCHEMA = (
    "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
    "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
)
INSERT_SQL = (
    "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?)"
)
ROWS = [
    (1, "cat-01", 1.5, 2, "one"),
    (2, "cat-02", 2.25, 3, "two"),
    (3, "cat-01", 4.0, True, "bool"),
    (4, 7, 6.0, "8", "text-numeric"),
    (5, "cat-01", 7.0, 2**63, "out-of-range"),
    (6, "cat-01", 8.0, 9.5, "float-to-int"),
    (7, True, 9.0, 0.0, "empty-text"),
]


def _engine(tmp_path, name, *, general=False):
    db = MyceliumDB.open(
        tmp_path / name, dim=4, compact=False, auto_flush=False, log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    if general:
        engine._insert_fast_plan = lambda *args, **kwargs: None
    engine.execute(SCHEMA)
    return db, engine


def _state(db):
    keys = sorted(db.keys())
    return [db.get(key)[1] for key in keys]


def test_quick_cache_passes_the_same_payloads_as_the_general_path(tmp_path):
    fast_db, fast_engine = _engine(tmp_path, "fast.myc")
    general_db, general_engine = _engine(tmp_path, "general.myc", general=True)
    try:
        for row in ROWS:
            fast_engine.execute(INSERT_SQL, row)
            general_engine.execute(INSERT_SQL, row)
        fast = _state(fast_db)
        general = _state(general_db)
        assert fast == general
        assert fast[2]["qty"] == 1  # bool in an INTEGER column
        assert fast[3]["category"] == "7"  # numeric text under TEXT affinity
        assert fast[3]["qty"] == 8  # numeric text under INTEGER affinity
        assert fast[4]["qty"] == float(2**63)  # out-of-range INTEGER becomes REAL
        assert fast[5]["qty"] == 9.5  # non-integral float stays REAL
        assert fast[6]["category"] == "1"  # bool under TEXT affinity
    finally:
        fast_db.close()
        general_db.close()


def test_quick_cache_skips_plan_and_catalog_lookup_after_first_insert(tmp_path):
    db, engine = _engine(tmp_path, "quick.myc")
    try:
        engine.execute(INSERT_SQL, ROWS[0])
        assert len(engine._insert_fast_memo) == 1
        engine._write_table = lambda name: (_ for _ in ()).throw(
            AssertionError("quick path re-resolved the table")
        )
        engine._insert_plan = lambda table, statement: (_ for _ in ()).throw(
            AssertionError("quick path re-resolved the plan")
        )
        engine.execute(INSERT_SQL, ROWS[1])
        assert _state(db)[1]["name"] == "two"
    finally:
        db.close()


def test_quick_cache_is_cleared_on_schema_change(tmp_path):
    db, engine = _engine(tmp_path, "schema.myc")
    try:
        engine.execute(INSERT_SQL, ROWS[0])
        assert engine._insert_fast_memo
        engine.execute("ALTER TABLE items ADD COLUMN extra TEXT")
        assert engine._insert_fast_memo == {}
        engine.execute(
            "INSERT INTO items (id, category, price, qty, name, extra) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (2, "cat-02", 2.5, 3, "two", "ok"),
        )
        rows = [tuple(row) for row in engine.execute(
            "SELECT id, extra FROM items ORDER BY id"
        ).rows]
        assert rows == [(1, None), (2, "ok")]
    finally:
        db.close()


def test_quick_cache_tracks_transaction_target_and_rolls_back(tmp_path):
    db, engine = _engine(tmp_path, "txn.myc")
    try:
        engine.execute(INSERT_SQL, ROWS[0])
        engine.execute("BEGIN")
        engine.execute(INSERT_SQL, (2, "cat-02", 2.5, 3, "two"))
        assert engine._insert_fast_memo[id(engine._parse_cached(INSERT_SQL))][1] is engine.db
        engine.execute("ROLLBACK")
        engine.execute(INSERT_SQL, (3, "cat-03", 3.5, 4, "three"))
        assert [row["name"] for row in _state(db)] == ["one", "three"]
    finally:
        db.close()


def test_quick_cache_still_rejects_duplicates_and_readonly_writes(tmp_path):
    db, engine = _engine(tmp_path, "guard.myc")
    try:
        engine.execute(INSERT_SQL, ROWS[0])
        with pytest.raises(SQLError) as caught:
            engine.execute(INSERT_SQL, ROWS[0])
        assert caught.value.code == "23505"
        db.readonly = True
        with pytest.raises(SQLError) as caught:
            engine.execute(INSERT_SQL, ROWS[1])
        assert caught.value.code == "25006"
    finally:
        db.close()
