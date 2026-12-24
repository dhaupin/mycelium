"""The prepared INSERT plan cache is reused and invalidated on schema changes."""

from __future__ import annotations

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


def _engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "prepared.myc",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(SCHEMA)
    return db, engine


def test_a_repeated_parameterized_insert_reuses_one_plan(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(INSERT_SQL, (1, "a", 1.5, 2, "one"))
        statement = engine._parse_cached(INSERT_SQL)
        table = engine._write_table(statement.table)
        first = engine._insert_plan(table, statement)
        for index in range(2, 25):
            engine.execute(INSERT_SQL, (index, "a", 1.5, 2, f"row-{index}"))
        assert engine._insert_plan(table, statement) is first
        assert len(engine._insert_plan_memo) == 1
        assert first[6] is not None
    finally:
        db.close()


def test_literal_insert_shapes_reuse_one_plan(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "INSERT INTO items (id, category, price, qty, name) "
            "VALUES (1, 'a', 1.5, 2, 'one')"
        )
        engine.execute(
            "INSERT INTO items (id, category, price, qty, name) "
            "VALUES (2, 'b', 2.5, 3, 'two')"
        )
        statement = engine._parse_cached(
            "INSERT INTO items (id, category, price, qty, name) "
            "VALUES (3, 'c', 3.5, 4, 'three')"
        )
        table = engine._write_table(statement.table)
        plan = engine._insert_plan(table, statement)
        assert len(engine._insert_plan_memo) == 1
        assert plan[0][0].name == "id"
        assert plan[6] is None  # a literal keeps the general insert path
    finally:
        db.close()


def test_alter_table_invalidates_a_cached_insert_plan(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(INSERT_SQL, (1, "a", 1.5, 2, "one"))
        assert len(engine._insert_plan_memo) == 1
        engine.execute("ALTER TABLE items ADD COLUMN extra TEXT")
        assert engine._insert_plan_memo == {}
        widened = (
            "INSERT INTO items (id, category, price, qty, name, extra) "
            "VALUES (?, ?, ?, ?, ?, ?)"
        )
        engine.execute(widened, (2, "b", 2.5, 3, "two", "ok"))
        rows = engine.execute(
            "SELECT id, name, extra FROM items ORDER BY id"
        ).rows
        assert [tuple(row) for row in rows] == [(1, "one", None), (2, "two", "ok")]
    finally:
        db.close()


def test_drop_and_recreate_invalidates_a_cached_insert_plan(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(INSERT_SQL, (1, "a", 1.5, 2, "one"))
        engine.execute("DROP TABLE items")
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL, "
            "category TEXT NOT NULL, price REAL NOT NULL, qty INTEGER NOT NULL)"
        )
        reordered = (
            "INSERT INTO items (id, name, category, price, qty) "
            "VALUES (?, ?, ?, ?, ?)"
        )
        engine.execute(reordered, (1, "one", "a", 1.5, 2))
        rows = engine.execute("SELECT id, name FROM items").rows
        assert [tuple(row) for row in rows] == [(1, "one")]
    finally:
        db.close()


def test_creating_a_trigger_invalidates_the_fast_insert_plan(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(INSERT_SQL, (1, "a", 1.5, 2, "one"))
        statement = engine._parse_cached(INSERT_SQL)
        table = engine._write_table(statement.table)
        assert engine._insert_plan(table, statement)[6] is not None
        engine.execute(
            "CREATE TRIGGER bump_qty AFTER INSERT ON items "
            "BEGIN UPDATE items SET qty = NEW.qty + 100 WHERE id = NEW.id; END"
        )
        engine.execute(INSERT_SQL, (2, "b", 2.5, 3, "two"))
        rows = engine.execute("SELECT id, qty FROM items ORDER BY id").rows
        assert [tuple(row) for row in rows] == [(1, 2), (2, 103)]
        assert engine._insert_plan(table, statement)[6] is None
        engine.execute("DROP TRIGGER bump_qty")
        engine.execute(INSERT_SQL, (3, "c", 3.5, 4, "three"))
        rows = engine.execute("SELECT id, qty FROM items ORDER BY id").rows
        assert [tuple(row) for row in rows] == [(1, 2), (2, 103), (3, 4)]
    finally:
        db.close()


def test_enabling_foreign_keys_invalidates_the_fast_insert_plan(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "fk.myc",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        engine.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY, label TEXT)")
        engine.execute(
            "CREATE TABLE child (id INTEGER PRIMARY KEY, "
            "parent INTEGER REFERENCES parent(id), note TEXT)"
        )
        insert = "INSERT INTO child (id, parent, note) VALUES (?, ?, ?)"
        engine.execute(insert, (1, 99, "orphan allowed while off"))
        statement = engine._parse_cached(insert)
        table = engine._write_table(statement.table)
        assert engine._insert_plan(table, statement)[6] is not None
        engine.execute("PRAGMA foreign_keys = ON")
        assert engine._insert_plan(table, statement)[6] is None
        with pytest.raises(SQLError) as error:
            engine.execute(insert, (2, 99, "orphan rejected while on"))
        assert error.value.code == "23503"
        assert engine.execute("SELECT count(*) FROM child").rows == ((1,),)
    finally:
        db.close()


def test_fast_insert_keeps_integer_and_text_rowid_values(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(INSERT_SQL, (42, "a", 1.5, 2, "one"))
        assert engine.last_insert_rowid == 42
    finally:
        db.close()
    text_db = MyceliumDB.open(
        tmp_path / "text-key.myc",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    text_engine = Engine(text_db, Catalog.from_store(text_db), dialect="sqlite")
    try:
        text_engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT)")
        text_engine.execute(
            "INSERT INTO notes (id, body) VALUES (?, ?)", ("alpha", "x")
        )
        assert text_engine.last_insert_rowid == "alpha"
    finally:
        text_db.close()
