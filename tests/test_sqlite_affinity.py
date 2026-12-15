"""SQ5: SQLite dynamic type affinity, query plans, and dialect boundaries."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


def _open(tmp_path, **options):
    return MyceliumDB.open(
        tmp_path / "sqlite.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        **options,
    )


def _engine(db, dialect="sqlite"):
    return Engine(db, Catalog.from_store(db), dialect=dialect)


def _declared(engine):
    engine.execute(
        "CREATE TABLE documents ("
        "id TEXT PRIMARY KEY, embedding BLOB, n INTEGER, r REAL, "
        "t TEXT, num NUMERIC, flag BOOLEAN)"
    )


def _insert(engine, key, n, r, t, num, flag):
    engine.execute(
        "INSERT INTO documents (id, embedding, n, r, t, num, flag) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [key, "[1,0,0,0]", n, r, t, num, flag],
    )


def test_sqlite_affinity_matches_storage_classes(tmp_path):
    db = _open(tmp_path)
    try:
        engine = _engine(db)
        _declared(engine)
        _insert(engine, "a", "10", "10", 10, "3.0", "1")
        _insert(engine, "b", "3.5", "3.5", 3.5, "3.5", 0)
        _insert(engine, "c", "abc", "abc", "abc", "abc", "abc")

        assert engine.execute(
            "SELECT n, r, t, num, flag FROM documents ORDER BY id"
        ).rows == (
            (10, 10.0, "10", 3, 1),
            (3.5, 3.5, "3.5", 3.5, 0),
            ("abc", "abc", "abc", "abc", "abc"),
        )
        assert engine.execute(
            "SELECT typeof(n), typeof(r), typeof(t), typeof(num), typeof(flag) "
            "FROM documents ORDER BY id"
        ).rows == (
            ("integer", "real", "text", "integer", "integer"),
            ("real", "real", "text", "real", "integer"),
            ("text", "text", "text", "text", "text"),
        )
    finally:
        db.close()


def test_sqlite_affinity_only_converts_lossless_values(tmp_path):
    db = _open(tmp_path)
    try:
        engine = _engine(db)
        _declared(engine)
        _insert(engine, "a", "3.0", "3", 3.5, "3.0", True)
        assert engine.execute(
            "SELECT n, r, t, num, flag, typeof(n), typeof(r), typeof(t) "
            "FROM documents"
        ).rows == ((3, 3.0, "3.5", 3, 1, "integer", "real", "text"),)
    finally:
        db.close()


def test_sqlite_comparisons_apply_column_affinity(tmp_path):
    db = _open(tmp_path)
    try:
        engine = _engine(db)
        _declared(engine)
        _insert(engine, "a", 10, 10, "9", 10, 1)
        _insert(engine, "b", 3.5, 3.5, "10", 3.5, 0)
        _insert(engine, "c", "abc", "abc", "abc", "abc", "abc")

        assert engine.execute(
            "SELECT id FROM documents WHERE n = '3.5'"
        ).rows == (("b",),)
        assert engine.execute(
            "SELECT id FROM documents WHERE t = 10"
        ).rows == (("b",),)
        assert engine.execute(
            "SELECT id FROM documents WHERE t > 9"
        ).rows == (("c",),)
        assert engine.execute(
            "SELECT id FROM documents WHERE n > '3' ORDER BY id"
        ).rows == (("a",), ("b",), ("c",))
        assert engine.execute(
            "SELECT id FROM documents WHERE n BETWEEN '3' AND '11' ORDER BY id"
        ).rows == (("a",), ("b",))
    finally:
        db.close()


def test_sqlite_range_filter_falls_back_to_scan(tmp_path):
    db = _open(tmp_path)
    try:
        engine = _engine(db)
        _declared(engine)
        _insert(engine, "a", 10, 10, "9", 10, 1)
        engine.execute("SELECT id FROM documents WHERE n > '3'")
        assert engine._last_plan["where"] is None
        assert engine._last_plan["fallback"] == "where_not_pushable"
    finally:
        db.close()


def test_declared_type_survives_reopen(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    try:
        engine = _engine(db)
        engine.execute(
            "CREATE TABLE documents ("
            "id TEXT PRIMARY KEY, embedding BLOB, title VARCHAR(255), "
            "price DECIMAL(10,2))"
        )
        assert engine.catalog.table("documents").column("title").declared_type == (
            "VARCHAR(255)"
        )
    finally:
        db.close()

    reopened = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    try:
        engine = _engine(reopened)
        assert engine.catalog.table("documents").column("title").declared_type == (
            "VARCHAR(255)"
        )
        assert engine.execute("PRAGMA table_info(documents)").rows == (
            (0, "id", "TEXT", 1, None, 1),
            (1, "embedding", "BLOB", 1, None, 0),
            (2, "title", "VARCHAR(255)", 0, None, 0),
            (3, "price", "DECIMAL(10,2)", 0, None, 0),
        )
    finally:
        reopened.close()


def test_postgres_and_mysql_keep_strict_integer_coercion(tmp_path):
    db = _open(tmp_path)
    try:
        db.put("a", [1, 0, 0, 0], {"price": 10})
        for dialect in ("postgres", "mysql"):
            engine = _engine(db, dialect)
            with pytest.raises(SQLError, match="invalid integer value"):
                engine.execute(
                    "INSERT INTO documents (id, embedding, price) "
                    "VALUES ('b', '[0,1,0,0]', 'abc')"
                )
    finally:
        db.close()


def test_explain_query_plan_is_sqlite_shaped(tmp_path):
    db = _open(tmp_path)
    try:
        engine = _engine(db)
        result = engine.execute(
            "EXPLAIN QUERY PLAN SELECT id FROM documents WHERE tenant = 't1'"
        )
        assert [column.name for column in result.columns] == [
            "id",
            "parent",
            "notused",
            "detail",
        ]
        assert result.rows == ((1, 0, 0, "SCAN documents"),)
        assert engine.execute(
            "EXPLAIN QUERY PLAN SELECT 1"
        ).rows == ((1, 0, 0, "SCAN CONSTANT ROW"),)

        with pytest.raises(SQLSyntaxError, match="sqlite dialect"):
            _engine(db, "postgres").execute(
                "EXPLAIN QUERY PLAN SELECT id FROM documents"
            )
    finally:
        db.close()
