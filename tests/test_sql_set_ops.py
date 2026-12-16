"""UNION, INTERSECT, and EXCEPT across PostgreSQL, MySQL, and SQLite."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import parse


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
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    catalog = Catalog.from_store(
        db, table="documents", key="id", vector="embedding"
    )
    try:
        yield Engine(db, catalog, dialect=request.param)
    finally:
        db.close()


def test_union_deduplicates(sql):
    assert sql.execute(
        "SELECT id FROM documents WHERE tenant = 't1' "
        "UNION SELECT id FROM documents WHERE tenant = 't2' ORDER BY id"
    ).rows == (("a",), ("b",), ("c",))
    assert sql.execute(
        "SELECT id FROM documents WHERE tenant = 't1' "
        "UNION SELECT id FROM documents WHERE tenant = 't1' ORDER BY id"
    ).rows == (("a",), ("b",))


def test_union_all_keeps_duplicates(sql):
    assert sql.execute(
        "SELECT id FROM documents UNION ALL SELECT id FROM documents ORDER BY id"
    ).rows == (("a",), ("a",), ("b",), ("b",), ("c",), ("c",))


def test_intersect_and_except(sql):
    assert sql.execute(
        "SELECT id FROM documents "
        "INTERSECT SELECT id FROM documents WHERE price >= 20 ORDER BY id"
    ).rows == (("b",), ("c",))
    assert sql.execute(
        "SELECT id FROM documents "
        "EXCEPT SELECT id FROM documents WHERE price >= 20 ORDER BY id"
    ).rows == (("a",),)


def test_set_operation_all_variants(sql):
    assert sql.execute(
        "SELECT id FROM documents WHERE id = 'a' "
        "UNION ALL SELECT id FROM documents WHERE id = 'a' "
        "UNION ALL SELECT id FROM documents WHERE id = 'a'"
    ).rows == (("a",), ("a",), ("a",))
    assert sql.execute(
        "SELECT id FROM documents WHERE id = 'a' "
        "INTERSECT ALL SELECT id FROM documents WHERE id = 'a'"
    ).rows == (("a",),)
    assert sql.execute(
        "SELECT id FROM documents WHERE id = 'a' "
        "EXCEPT ALL SELECT id FROM documents WHERE id = 'a'"
    ).rows == ()
    assert sql.execute(
        "SELECT tenant FROM documents "
        "INTERSECT ALL SELECT tenant FROM documents WHERE tenant = 't1' "
        "ORDER BY tenant"
    ).rows == (("t1",), ("t1",))
    assert sql.execute(
        "SELECT tenant FROM documents "
        "EXCEPT ALL SELECT tenant FROM documents WHERE tenant = 't1'"
    ).rows == (("t2",),)


def test_set_operation_order_limit_and_precedence(sql):
    assert sql.execute(
        "SELECT id, title FROM documents WHERE tenant = 't1' "
        "UNION SELECT id, title FROM documents WHERE tenant = 't2' "
        "ORDER BY id LIMIT 2"
    ).rows == (("a", "alpha"), ("b", "beta"))
    assert sql.execute(
        "SELECT id FROM documents "
        "UNION SELECT id FROM documents "
        "INTERSECT SELECT id FROM documents WHERE price >= 20 ORDER BY id"
    ).rows == (("a",), ("b",), ("c",))


def test_set_operation_inside_cte_and_view(sql):
    assert sql.execute(
        "WITH both AS ("
        "SELECT id FROM documents WHERE tenant = 't1' "
        "UNION SELECT id FROM documents WHERE tenant = 't2'"
        ") SELECT id FROM both ORDER BY id"
    ).rows == (("a",), ("b",), ("c",))
    sql.execute(
        "CREATE VIEW both AS "
        "SELECT id FROM documents WHERE tenant = 't1' "
        "UNION SELECT id FROM documents WHERE tenant = 't2'"
    )
    assert sql.execute("SELECT id FROM both ORDER BY id").rows == (
        ("a",),
        ("b",),
        ("c",),
    )


def test_set_operation_keeps_duplicate_output_columns(sql):
    assert sql.execute(
        "SELECT id, id FROM documents WHERE id = 'a' "
        "UNION ALL SELECT id, id FROM documents WHERE id = 'b' ORDER BY 1"
    ).rows == (("a", "a"), ("b", "b"))


def test_set_operation_column_count_is_checked(sql):
    with pytest.raises(SQLError) as error:
        sql.execute("SELECT id FROM documents UNION SELECT id, title FROM documents")
    assert error.value.code == "42601"


def test_set_operations_parse_in_every_dialect():
    for dialect in ("postgres", "mysql", "sqlite"):
        assert parse(
            "SELECT 1 UNION ALL SELECT 2 INTERSECT SELECT 3 EXCEPT SELECT 4",
            dialect=dialect,
        )
