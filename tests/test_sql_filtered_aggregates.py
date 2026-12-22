"""Filtered single-table aggregates and prefixed group-bys."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def build(path):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector=None),
        dialect="postgres",
    )
    for table in ("items", "other"):
        engine.execute(
            f"CREATE TABLE {table} "
            "(id TEXT PRIMARY KEY, category TEXT, price REAL, qty INTEGER)"
        )
        for index in range(80):
            price = (index % 17) / 4.0
            engine.execute(
                f"INSERT INTO {table} (id, category, price, qty) "
                f"VALUES ('k{index:03d}', 'cat-{index % 4}', "
                f"{price!r}, {index % 10})"
            )
        engine.execute(
            f"INSERT INTO {table} (id, category, price, qty) "
            "VALUES ('k080', 'cat-1', NULL, NULL)"
        )
    db.build_payload_index()
    return db, engine


def row_answer(db, sql):
    engine = Engine(
        db,
        Catalog.from_store(db, table="docs", key="id", vector=None),
        dialect="postgres",
    )
    engine._fast_aggregates = lambda *args, **kwargs: None
    engine._fast_group_counts = lambda *args, **kwargs: None
    engine._fast_group_aggregate = lambda *args, **kwargs: None
    return [tuple(row) for row in engine.execute(sql).rows]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*), sum(qty), avg(price), min(price), max(price) "
        "FROM items WHERE category = 'cat-1' AND qty > 3",
        "SELECT count(*), sum(qty), avg(price), min(price), max(price) "
        "FROM items WHERE category = 'cat-1' AND qty > 999",
        "SELECT count(*), sum(qty), avg(price), min(price), max(price) "
        "FROM items WHERE qty > 3",
        "SELECT count(*), sum(qty), avg(qty), min(qty), max(qty), "
        "count(DISTINCT category) FROM items WHERE category = 'cat-2'",
        "SELECT sum(price), avg(price), count(price) FROM items "
        "WHERE category = 'cat-0' AND qty >= 2",
    ],
)
def test_prefixed_filtered_aggregates_match_the_row_path(tmp_path, sql):
    db, engine = build(tmp_path / "filtered.npz")
    try:
        fast = [tuple(row) for row in engine.execute(sql).rows]
        slow = row_answer(db, sql)
    finally:
        db.close()
    assert fast == slow


def test_filtered_float_aggregate_uses_the_payload_path(tmp_path):
    db, engine = build(tmp_path / "float.npz")

    def refuse(*args, **kwargs):
        raise AssertionError("filtered float aggregate used the row path")

    engine._scan_rows = refuse
    try:
        rows = engine.execute(
            "SELECT count(*), sum(qty), avg(price), min(price), max(price) "
            "FROM items WHERE category = 'cat-1' AND qty > 3"
        ).rows
    finally:
        db.close()
    assert rows == ((12, 84, 1.9375, 0.0, 3.75),)


def test_prefixed_integer_aggregate_uses_the_index(tmp_path):
    db, engine = build(tmp_path / "integer.npz")

    def refuse(*args, **kwargs):
        raise AssertionError("prefixed integer aggregate used the row path")

    engine._fast_group_aggregate = refuse
    engine._scan_rows = refuse
    try:
        rows = engine.execute(
            "SELECT count(*), sum(qty), avg(qty), min(qty), max(qty) "
            "FROM items WHERE category = 'cat-1' AND qty > 3"
        ).rows
    finally:
        db.close()
    assert rows == ((12, 84, 7.0, 5, 9),)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT category, count(*), sum(qty), avg(qty), min(qty), max(qty) "
        "FROM items WHERE qty > 2 GROUP BY category ORDER BY category",
        "SELECT category, count(*), sum(qty) FROM items WHERE qty > 2 "
        "GROUP BY category HAVING count(*) > 5 ORDER BY category",
        "SELECT category, count(DISTINCT qty), count(*) FROM items "
        "WHERE qty >= 0 GROUP BY category ORDER BY category",
        "SELECT category, count(*), sum(qty), avg(price) FROM items "
        "WHERE qty > 2 GROUP BY category ORDER BY category",
        "SELECT category, qty, count(*), sum(qty) FROM items "
        "WHERE qty > 2 GROUP BY category, qty ORDER BY category, qty",
    ],
)
def test_prefixed_grouped_aggregates_match_the_row_path(tmp_path, sql):
    db, engine = build(tmp_path / "grouped.npz")
    try:
        fast = [tuple(row) for row in engine.execute(sql).rows]
        slow = row_answer(db, sql)
    finally:
        db.close()
    assert fast == slow


def test_prefixed_integer_group_by_uses_the_index(tmp_path):
    db, engine = build(tmp_path / "group-index.npz")

    def refuse(*args, **kwargs):
        raise AssertionError("prefixed integer group-by used the payload path")

    engine._fast_group_aggregate = refuse
    try:
        rows = engine.execute(
            "SELECT category, count(*), sum(qty) FROM items "
            "WHERE qty > 2 GROUP BY category ORDER BY category"
        ).rows
    finally:
        db.close()
    assert [tuple(row) for row in rows] == [
        ("cat-0", 12, 72),
        ("cat-1", 16, 96),
        ("cat-2", 12, 72),
        ("cat-3", 16, 96),
    ]


def test_filtered_aggregate_sees_staged_transaction_rows(tmp_path):
    db, engine = build(tmp_path / "transaction.npz")
    try:
        transaction = db.transaction()
        transaction.put(
            "items\x1fstaged",
            [0.0, 0.0],
            {"category": "cat-1", "price": 99.5, "qty": 9},
        )
        staged = Engine(
            transaction,
            Catalog.from_store(db, table="docs", key="id", vector=None),
            dialect="postgres",
        )
        rows = staged.execute(
            "SELECT count(*), sum(qty), avg(price) FROM items "
            "WHERE category = 'cat-1' AND qty > 8 AND price > 50"
        ).rows
    finally:
        transaction.rollback()
        db.close()
    assert rows == ((1, 9, 99.5),)
