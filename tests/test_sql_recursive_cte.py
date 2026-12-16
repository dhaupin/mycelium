"""WITH RECURSIVE across PostgreSQL, MySQL, and SQLite."""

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
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    catalog = Catalog.from_store(
        db, table="documents", key="id", vector="embedding"
    )
    try:
        yield Engine(db, catalog, dialect=request.param)
    finally:
        db.close()


def test_recursive_union_all(sql):
    assert sql.execute(
        "WITH RECURSIVE t(n) AS ("
        "SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 5"
        ") SELECT n FROM t ORDER BY n"
    ).rows == ((1,), (2,), (3,), (4,), (5,))


def test_recursive_union_deduplicates(sql):
    assert sql.execute(
        "WITH RECURSIVE t(n) AS ("
        "SELECT 1 UNION SELECT (n + 1) % 3 FROM t WHERE n < 10"
        ") SELECT n FROM t ORDER BY n"
    ).rows == ((0,), (1,), (2,))


def test_recursive_cte_feeds_aggregate(sql):
    assert sql.execute(
        "WITH RECURSIVE t(n) AS ("
        "SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 3"
        ") SELECT sum(n) FROM t"
    ).rows == ((6,),)


def test_recursive_keyword_allows_non_recursive_cte(sql):
    assert sql.execute(
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION SELECT 2) SELECT n FROM t ORDER BY n"
    ).rows == ((1,), (2,))


def test_recursive_cte_requires_union(sql):
    with pytest.raises(SQLError) as error:
        sql.execute("WITH RECURSIVE t(n) AS (SELECT 1 FROM t) SELECT n FROM t")
    assert error.value.code == "42P19"


def test_recursive_cte_guard(sql):
    with pytest.raises(SQLError) as error:
        sql.execute(
            "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t) "
            "SELECT n FROM t"
        )
    assert error.value.code == "54000"


def test_recursive_cte_row_guard(sql, monkeypatch):
    import mycelium_ext.adapters.sql.executor as executor

    monkeypatch.setattr(executor, "MAX_RECURSIVE_ROWS", 3)
    with pytest.raises(SQLError, match="100000 rows") as error:
        sql.execute(
            "WITH RECURSIVE t(n) AS ("
            "SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 5"
            ") SELECT n FROM t"
        )
    assert error.value.code == "54000"
