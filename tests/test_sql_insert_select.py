"""INSERT ... SELECT across PostgreSQL, MySQL, and SQLite."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


@pytest.fixture(params=["postgres", "mysql", "sqlite"])
def sql(tmp_path, request):
    db = MyceliumDB.open(
        tmp_path / f"{request.param}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta"})
    catalog = Catalog.from_store(
        db, table="documents", key="id", vector="embedding"
    )
    try:
        yield Engine(db, catalog, dialect=request.param)
    finally:
        db.close()


def test_insert_select_copies_rows(sql):
    sql.execute(
        "CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)"
    )
    result = sql.execute(
        "INSERT INTO copied (id, title, embedding) "
        "SELECT id, title, embedding FROM documents WHERE tenant = 't1'"
    )
    assert result.tag == "INSERT 0 2"
    assert sql.execute("SELECT id, title FROM copied ORDER BY id").rows == (
        ("a", "alpha"),
        ("b", "beta"),
    )


def test_insert_select_with_cte(sql):
    sql.execute("CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)")
    sql.execute(
        "INSERT INTO copied (id, title, embedding) "
        "WITH chosen AS (SELECT id, title, embedding FROM documents WHERE id = 'b') "
        "SELECT id, title, embedding FROM chosen"
    )
    assert sql.execute("SELECT id, title FROM copied").rows == (("b", "beta"),)


def test_insert_select_with_set_operation(sql):
    sql.execute("CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)")
    sql.execute(
        "INSERT INTO copied (id, title, embedding) "
        "SELECT id, title, embedding FROM documents WHERE id = 'a' "
        "UNION ALL "
        "SELECT id, title, embedding FROM documents WHERE id = 'b'"
    )
    assert sql.execute("SELECT id, title FROM copied ORDER BY id").rows == (
        ("a", "alpha"),
        ("b", "beta"),
    )


def test_insert_select_with_recursive_cte(sql):
    sql.execute("CREATE TABLE nums (id TEXT PRIMARY KEY, n INTEGER)")
    sql.execute(
        "INSERT INTO nums (id, n) "
        "WITH RECURSIVE t(n) AS ("
        "SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 3"
        ") SELECT CAST(n AS TEXT), n FROM t"
    )
    assert sql.execute("SELECT id, n FROM nums ORDER BY n").rows == (
        ("1", 1),
        ("2", 2),
        ("3", 3),
    )


def test_insert_select_returning(sql):
    if not sql.dialect.returning:
        # MySQL has no RETURNING; add RETURNING to the MySQL dialect to run this.
        pytest.skip("RETURNING is not supported by this dialect")
    sql.execute("CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)")
    result = sql.execute(
        "INSERT INTO copied (id, title, embedding) "
        "SELECT id, title, embedding FROM documents WHERE id = 'b' "
        "RETURNING id, title"
    )
    assert result.rows == (("b", "beta"),)


def test_insert_select_column_count_is_checked(sql):
    sql.execute("CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)")
    with pytest.raises(SQLError) as error:
        sql.execute(
            "INSERT INTO copied (id, title, embedding) SELECT id, title FROM documents"
        )
    assert error.value.code == "42601"


def test_insert_select_conflict_paths(sql):
    sql.execute("CREATE TABLE copied (id TEXT PRIMARY KEY, title TEXT, embedding BLOB)")
    sql.execute(
        "INSERT INTO copied (id, title, embedding) "
        "SELECT id, title, embedding FROM documents WHERE id = 'a'"
    )
    if sql.dialect.name == "mysql":
        sql.execute(
            "INSERT INTO copied (id, title, embedding) "
            "SELECT id, title, embedding FROM documents WHERE id = 'a' "
            "ON DUPLICATE KEY UPDATE title = 'duplicate'"
        )
        expected = (("a", "duplicate"),)
    else:
        sql.execute(
            "INSERT INTO copied (id, title, embedding) "
            "SELECT id, title, embedding FROM documents WHERE id = 'a' "
            "ON CONFLICT (id) DO UPDATE SET title = excluded.title"
        )
        expected = (("a", "alpha"),)
    assert sql.execute("SELECT id, title FROM copied").rows == expected
