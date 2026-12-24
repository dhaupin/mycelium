"""The INSERT floor: bound coercers, positional parameters, and one batch write."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.mysql import ADAPTER as MYSQL
from mycelium_ext.adapters.sql.postgres import ADAPTER as POSTGRES
from mycelium_ext.adapters.sql.sqlite import ADAPTER as SQLITE


def rows(engine, sql):
    return [tuple(row) for row in engine.execute(sql).rows]


def open_engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "floor.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    return db, Engine(db, Catalog.from_store(db), dialect="sqlite")


@pytest.mark.parametrize(
    "declared",
    ["INTEGER", "REAL", "TEXT", "BLOB", "NUMERIC", "VARCHAR(8)", "DOUBLE", ""],
)
@pytest.mark.parametrize(
    "value",
    [3, -7, 2.5, "12", " 4 ", "abc", "", True, False, b"raw", 2.0, 10**30],
)
def test_the_bound_coercer_matches_the_general_path(declared, value):
    bound = SQLITE.coerce_plan(declared)
    assert bound is not None
    assert bound(value) == SQLITE.coerce_value(value, declared)


def test_the_bound_coercer_is_absent_for_a_vector_column():
    assert SQLITE.coerce_plan("vector") is None


@pytest.mark.parametrize("adapter", [POSTGRES, MYSQL])
def test_a_dialect_without_fixed_rules_keeps_the_general_path(adapter):
    bound = adapter.coerce_plan("INTEGER")
    assert bound(5) == adapter.coerce_value(5, "INTEGER")


def test_a_positional_parameter_tuple_inserts(tmp_path):
    db, engine = open_engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER, label TEXT)"
        )
        engine.execute("INSERT INTO t (id, n, label) VALUES (?, ?, ?)", (1, 2, "two"))
        assert [tuple(row) for row in engine.execute("SELECT id, n, label FROM t").rows] == [(1, 2, "two")]
    finally:
        db.close()


def test_a_missing_positional_parameter_is_a_42P02(tmp_path):
    db, engine = open_engine(tmp_path)
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        with pytest.raises(SQLError) as error:
            engine.execute("INSERT INTO t (id, n) VALUES (?, ?)", (1,))
        assert error.value.code == "42P02"
    finally:
        db.close()


def test_a_named_parameter_insert_still_works(tmp_path):
    db, engine = open_engine(tmp_path)
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("INSERT INTO t (id, n) VALUES (:id, :n)", {"id": 4, "n": 5})
        assert rows(engine, "SELECT n FROM t WHERE id = 4") == [(5,)]
    finally:
        db.close()


def test_a_null_value_skips_the_coercer(tmp_path):
    """TEXT affinity would turn None into 'None', so the loop passes it through."""
    db, engine = open_engine(tmp_path)
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, label TEXT)")
        engine.execute("INSERT INTO t (id, label) VALUES (?, ?)", (1, None))
        assert rows(engine, "SELECT label FROM t") == [(None,)]
    finally:
        db.close()


def test_a_multi_row_insert_is_one_batch_write(tmp_path):
    """One statement must reach the store as one `put_many`, not a write per row."""
    db, engine = open_engine(tmp_path)
    calls = []
    original = db.store.put_many

    def spy(keys, vectors, payloads, **kwargs):
        keys = list(keys)
        calls.append(len(keys))
        return original(keys, vectors, payloads, **kwargs)

    db.store.put_many = spy
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        values = ", ".join(["(?, ?)"] * 50)
        flat = [value for index in range(50) for value in (index, index * 2)]
        engine.execute(f"INSERT INTO t (id, n) VALUES {values}", tuple(flat))
        assert calls == [50]
        assert rows(engine, "SELECT count(*) FROM t") == [(50,)]
    finally:
        db.close()


def test_a_single_row_insert_uses_the_single_put(tmp_path):
    db, engine = open_engine(tmp_path)
    calls = []
    original = db.store.put

    def spy(key, vector, payload, **kwargs):
        calls.append(key)
        return original(key, vector, payload, **kwargs)

    db.store.put = spy
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        engine.execute("INSERT INTO t (id, n) VALUES (?, ?)", (1, 2))
        assert len(calls) == 1
    finally:
        db.close()


def test_autoincrement_still_continues_after_a_bound_insert(tmp_path):
    db, engine = open_engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, n INTEGER)"
        )
        engine.execute("INSERT INTO t (n) VALUES (?)", (10,))
        engine.execute("INSERT INTO t (n) VALUES (?)", (20,))
        assert rows(engine, "SELECT id FROM t ORDER BY id") == [(1,), (2,)]
        engine.execute("INSERT INTO t (id, n) VALUES (?, ?)", (40, 30))
        engine.execute("INSERT INTO t (n) VALUES (?)", (40,))
        assert rows(engine, "SELECT max(id) FROM t") == [(41,)]
    finally:
        db.close()


def test_a_duplicate_key_inside_one_statement_still_fails(tmp_path):
    db, engine = open_engine(tmp_path)
    try:
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, n INTEGER)")
        with pytest.raises(SQLError) as error:
            engine.execute("INSERT INTO t (id, n) VALUES (1, 1), (1, 2)")
        assert error.value.code == "23505"
        assert rows(engine, "SELECT count(*) FROM t") == [(0,)]
    finally:
        db.close()
