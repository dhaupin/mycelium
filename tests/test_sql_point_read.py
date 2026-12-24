"""Tests for the compiled primary-key point read.

The point path caches one plan per statement shape, so these cases pin the
replay rules: a plan may only be reused for the same table, alias and bound
value node, and it must never answer for a different literal or a changed
table shape.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "point.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"title": "alpha", "price": 10, "tag": None})
    db.put("b", [0, 1, 0, 0], {"title": "beta", "price": 20, "tag": "x"})
    db.put("c", [0, 0, 1, 0], {"title": "gamma", "price": 30, "tag": "y"})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        yield Engine(db, catalog, dialect="sqlite")
    finally:
        db.close()


def rows(engine, sql, params=None):
    result = engine.execute(sql, params)
    return [dict(zip([column.name for column in result.columns], row)) for row in result.rows]


def test_point_read_replays_one_plan_per_bound_shape(engine):
    for _ in range(50):
        assert rows(engine, "SELECT * FROM documents WHERE id = ?", ("a",))[0]["title"] == "alpha"
        assert rows(engine, "SELECT * FROM documents WHERE id = ?", ("b",))[0]["title"] == "beta"
    assert len(engine._point_plan_quick) == 1


def test_point_read_keeps_each_literal_apart(engine):
    assert rows(engine, "SELECT title FROM documents WHERE id = 'a'")[0]["title"] == "alpha"
    assert rows(engine, "SELECT title FROM documents WHERE id = 'b'")[0]["title"] == "beta"
    assert rows(engine, "SELECT title FROM documents WHERE id = 'a'")[0]["title"] == "alpha"


def test_point_read_miss_returns_no_rows(engine):
    assert rows(engine, "SELECT * FROM documents WHERE id = ?", ("nope",)) == []


def test_point_read_alias_and_projection(engine):
    assert rows(engine, "SELECT d.title FROM documents d WHERE d.id = ?", ("c",)) == [
        {"title": "gamma"}
    ]
    assert rows(engine, "SELECT d.price FROM documents AS d WHERE ? = d.id", ("c",)) == [
        {"price": 30}
    ]


def test_point_read_result_columns_repeat_across_calls(engine):
    first = engine.execute("SELECT * FROM documents WHERE id = ?", ("a",))
    second = engine.execute("SELECT * FROM documents WHERE id = ?", ("a",))
    assert first.columns == second.columns
    assert [column.oid for column in first.columns] == [column.oid for column in second.columns]


def test_point_read_survives_a_table_change(engine):
    assert rows(engine, "SELECT * FROM documents WHERE id = ?", ("a",))[0]["title"] == "alpha"
    engine.execute("ALTER TABLE documents ADD COLUMN extra TEXT")
    found = rows(engine, "SELECT * FROM documents WHERE id = ?", ("a",))
    assert found[0]["title"] == "alpha"
    assert found[0]["extra"] is None


def test_point_read_follows_sqlite_affinity_for_an_integer_key(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "nums.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db, table="nums", key="id", vector="embedding")
    engine = Engine(db, catalog, dialect="sqlite")
    try:
        engine.execute("CREATE TABLE nums (id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT)")
        engine.execute("INSERT INTO nums (id, label) VALUES (7, 'seven')")
        assert rows(engine, "SELECT label FROM nums WHERE id = ?", (7,)) == [{"label": "seven"}]
        assert rows(engine, "SELECT label FROM nums WHERE id = 7") == [{"label": "seven"}]
        assert rows(engine, "SELECT label FROM nums WHERE id = ?", (8,)) == []
    finally:
        db.close()
