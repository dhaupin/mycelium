"""Explicit COLLATE expressions across SQLite, PostgreSQL, and MySQL."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture()
def engines(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "collation.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"title": "alpha"})
    db.put("b", [0, 1, 0, 0], {"title": "Beta"})
    db.put("c", [0, 0, 1, 0], {"title": "ALPHA"})
    db.put("d", [0, 0, 0, 1], {"title": "beta "})
    try:
        yield {
            name: Engine(db, Catalog.from_store(db), dialect=name)
            for name in ("postgres", "mysql", "sqlite")
        }
    finally:
        db.close()


def _value(engine, sql):
    return engine.execute("SELECT " + sql).rows[0][0]


def test_sqlite_collation_comparison_and_like(engines):
    sqlite = engines["sqlite"]
    assert _value(sqlite, "'ABC' = 'abc' COLLATE NOCASE") is True
    assert _value(sqlite, "'ABC' COLLATE NOCASE = 'abc'") is True
    assert _value(sqlite, "'ABC' = 'abc' COLLATE BINARY") is False
    assert _value(sqlite, "'a ' = 'a' COLLATE RTRIM") is True
    assert _value(sqlite, "'a ' = 'a' COLLATE BINARY") is False
    assert _value(sqlite, "'ABC' LIKE 'a%' COLLATE NOCASE") is True
    assert _value(sqlite, "'ABC' LIKE 'a%' COLLATE BINARY") is False


def test_sqlite_collation_order_group_and_distinct(engines):
    sqlite = engines["sqlite"]
    assert sqlite.execute(
        "SELECT id FROM documents WHERE title = 'ALPHA' COLLATE NOCASE ORDER BY id"
    ).rows == (("a",), ("c",))
    assert sqlite.execute(
        "SELECT id FROM documents ORDER BY title COLLATE NOCASE, id"
    ).rows == (("a",), ("c",), ("b",), ("d",))
    assert sqlite.execute(
        "SELECT DISTINCT title COLLATE NOCASE FROM documents ORDER BY title COLLATE NOCASE"
    ).rows == (("alpha",), ("Beta",), ("beta ",))


def test_postgres_and_mysql_explicit_collations(engines):
    assert _value(engines["postgres"], "'ABC' = 'abc' COLLATE \"C\"") is False
    assert _value(engines["mysql"], "'ABC' = 'abc' COLLATE utf8mb4_bin") is False
    assert _value(engines["mysql"], "'ABC' = 'abc' COLLATE utf8mb4_general_ci") is True
    assert engines["mysql"].execute(
        "SELECT id FROM documents ORDER BY title COLLATE utf8mb4_bin, id"
    ).rows == (("c",), ("b",), ("a",), ("d",))


def test_unknown_collation_fails_closed(engines):
    with pytest.raises(SQLError, match="collation"):
        _value(engines["sqlite"], "'a' COLLATE missing")
    with pytest.raises(SQLError, match="collation"):
        _value(engines["postgres"], "'a' COLLATE missing")
    with pytest.raises(SQLError, match="collation"):
        _value(engines["mysql"], "'a' COLLATE missing")
