"""The column join aggregate must answer exactly what the row join answers."""

from __future__ import annotations

import math

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

ITEMS = [
    (1, "a", 10.0, 2, "one"),
    (2, "a", 5.0, 3, "two"),
    (3, "b", 7.5, 4, "three"),
    (4, "b", 2.0, None, "four"),
    (5, "c", 12.0, 6, "five"),
    (6, "d", 1.0, 1, "six"),
]

DIM = [
    ("a", "alpha", 2.0),
    ("b", "beta", 3.0),
    ("c", "gamma", 0.5),
]


def _engine(tmp_path, name="join.npz", duplicate=None):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute(
        "CREATE TABLE items ("
        "id INTEGER PRIMARY KEY, "
        "category TEXT NOT NULL, "
        "price REAL NOT NULL, "
        "qty INTEGER, "
        "name TEXT NOT NULL)"
    )
    engine.execute(
        "CREATE TABLE dim (category TEXT PRIMARY KEY, label TEXT NOT NULL, "
        "weight REAL NOT NULL)"
    )
    for key, category, price, qty, name in ITEMS:
        qty_sql = "NULL" if qty is None else str(qty)
        engine.execute(
            "INSERT INTO items (id, category, price, qty, name) VALUES "
            f"({key}, '{category}', {price}, {qty_sql}, '{name}')"
        )
    for category, label, weight in DIM:
        engine.execute(
            "INSERT INTO dim (category, label, weight) VALUES "
            f"('{category}', '{label}', {weight})"
        )
    if duplicate:
        engine.execute(
            "INSERT INTO dim (category, label, weight) VALUES "
            f"('{duplicate[0]}', '{duplicate[1]}', {duplicate[2]})"
        )
    return db, engine


def _close(a, b):
    if isinstance(a, float) or isinstance(b, float):
        if a is None or b is None:
            return a is b
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    return a == b


def _same_rows(left, right):
    if len(left) != len(right):
        return False
    return all(
        len(a) == len(b) and all(_close(x, y) for x, y in zip(a, b))
        for a, b in zip(left, right)
    )


def _both(engine, sql, params=None, ordered=False):
    """Return the column-path rows and the row-path rows for one query."""
    column = [tuple(row) for row in engine.execute(sql, params=params).rows]
    original = Engine._column_join_aggregate
    Engine._column_join_aggregate = lambda *args, **kwargs: None
    try:
        row = [tuple(item) for item in engine.execute(sql, params=params).rows]
    finally:
        Engine._column_join_aggregate = original
    if not ordered:
        column = sorted(column, key=repr)
        row = sorted(row, key=repr)
    return column, row


def _column_path_used(engine, sql, params=None):
    seen = []
    original = Engine._column_join_aggregate

    def wrapper(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        seen.append(result is not None)
        return result

    Engine._column_join_aggregate = wrapper
    try:
        engine.execute(sql, params=params)
    finally:
        Engine._column_join_aggregate = original
    return seen


@pytest.fixture()
def engine(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        yield engine
    finally:
        db.close()


SHAPES = [
    (
        "SELECT i.category, d.label, count(*), sum(i.qty), sum(i.price * d.weight) "
        "FROM items i JOIN dim d ON i.category = d.category "
        "GROUP BY i.category, d.label"
    ),
    (
        "SELECT i.category, count(*), sum(i.qty), avg(i.price), min(i.price), "
        "max(i.price) FROM items i JOIN dim d ON i.category = d.category "
        "GROUP BY i.category"
    ),
    (
        "SELECT d.label, count(*), sum(i.price) FROM items i JOIN dim d "
        "ON i.category = d.category GROUP BY d.label"
    ),
    (
        "SELECT count(*), sum(i.qty), avg(i.price * d.weight) FROM items i "
        "JOIN dim d ON i.category = d.category"
    ),
    (
        "SELECT i.category, count(i.qty), sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category"
    ),
    (
        "SELECT i.category, d.label, count(*) FROM items i "
        "JOIN dim d ON i.category = d.category WHERE i.price > 5 "
        "GROUP BY i.category, d.label"
    ),
    (
        "SELECT i.category, d.label, count(*), sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category WHERE i.category = ? "
        "GROUP BY i.category, d.label"
    ),
    (
        "SELECT i.category, d.label, count(*) FROM items i "
        "JOIN dim d ON i.category = d.category WHERE d.weight >= 2 "
        "GROUP BY i.category, d.label"
    ),
    (
        "SELECT i.category, d.label, count(*) FROM items i "
        "JOIN dim d ON i.category = d.category WHERE i.qty >= 2 AND i.price < 11 "
        "GROUP BY i.category, d.label"
    ),
    (
        "SELECT i.category, d.label, sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category, d.label "
        "ORDER BY i.category DESC, d.label ASC"
    ),
    (
        "SELECT i.category, d.label, count(*) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category, d.label "
        "ORDER BY i.category LIMIT 2 OFFSET 1"
    ),
]


@pytest.mark.parametrize("sql", SHAPES)
def test_column_join_matches_row_path(engine, sql):
    params = ("a",) if "= ?" in sql else None
    ordered = "ORDER BY" in sql
    column, row = _both(engine, sql, params, ordered=ordered)
    assert column == row or _same_rows(column, row)


@pytest.mark.parametrize("sql", SHAPES[:3] + SHAPES[5:])
def test_column_join_is_used(engine, sql):
    params = ("a",) if "= ?" in sql else None
    assert _column_path_used(engine, sql, params) == [True]


def test_column_join_skips_a_duplicate_right_key(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "fan.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, "
            "category TEXT NOT NULL, price REAL NOT NULL)"
        )
        engine.execute(
            "CREATE TABLE tags (id INTEGER PRIMARY KEY, "
            "category TEXT NOT NULL, label TEXT NOT NULL)"
        )
        for key, category, price in [(1, "a", 1.0), (2, "a", 2.0), (3, "b", 3.0)]:
            engine.execute(
                "INSERT INTO items (id, category, price) VALUES "
                f"({key}, '{category}', {price})"
            )
        for key, category, label in [
            (1, "a", "first"),
            (2, "a", "second"),
            (3, "b", "only"),
        ]:
            engine.execute(
                "INSERT INTO tags (id, category, label) VALUES "
                f"({key}, '{category}', '{label}')"
            )
        sql = (
            "SELECT i.category, count(*) FROM items i "
            "JOIN tags t ON i.category = t.category GROUP BY i.category"
        )
        assert _column_path_used(engine, sql) == [False]
        column, row = _both(engine, sql)
        assert _same_rows(column, row)
    finally:
        db.close()


def test_column_join_skips_a_left_join(engine):
    sql = (
        "SELECT i.category, count(*) FROM items i LEFT JOIN dim d "
        "ON i.category = d.category GROUP BY i.category"
    )
    assert _column_path_used(engine, sql) == [False]
    column, row = _both(engine, sql)
    assert _same_rows(column, row)


def test_column_join_skips_a_mixed_side_filter(engine):
    sql = (
        "SELECT i.category, count(*) FROM items i JOIN dim d "
        "ON i.category = d.category WHERE i.price > d.weight GROUP BY i.category"
    )
    assert _column_path_used(engine, sql) == [False]
    column, row = _both(engine, sql)
    assert _same_rows(column, row)


def test_column_join_skips_having(engine):
    sql = (
        "SELECT i.category, count(*) FROM items i JOIN dim d "
        "ON i.category = d.category GROUP BY i.category HAVING count(*) > 1"
    )
    assert _column_path_used(engine, sql) == [False]
    column, row = _both(engine, sql)
    assert _same_rows(column, row)


def test_column_join_skips_an_extra_condition(engine):
    sql = (
        "SELECT i.category, count(*) FROM items i JOIN dim d "
        "ON i.category = d.category AND d.weight > 1 GROUP BY i.category"
    )
    assert _column_path_used(engine, sql) == [False]
    column, row = _both(engine, sql)
    assert _same_rows(column, row)


def test_column_join_matches_row_path_after_a_write(engine):
    sql = (
        "SELECT i.category, d.label, count(*), sum(i.qty) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category, d.label"
    )
    before, _ = _both(engine, sql)
    engine.execute(
        "INSERT INTO items (id, category, price, qty, name) VALUES "
        "(7, 'a', 3.5, 5, 'seven')"
    )
    column, row = _both(engine, sql)
    assert _same_rows(column, row)
    assert column != before


def test_column_join_key_column_reads_the_storage_key(tmp_path):
    """A right-side key column is not in the payload; the keys answer it."""
    db, engine = _engine(tmp_path)
    try:
        sql = (
            "SELECT d.category, count(*) FROM items i "
            "JOIN dim d ON i.category = d.category GROUP BY d.category"
        )
        assert _column_path_used(engine, sql) == [True]
        column, row = _both(engine, sql)
        assert _same_rows(column, row)
        assert {name for name, _ in column} == {"a", "b", "c"}
    finally:
        db.close()


def test_column_join_drops_a_left_row_without_a_match(tmp_path):
    """A left row with no right match does not appear in an inner join."""
    sql = (
        "SELECT i.category, count(*) FROM items i "
        "JOIN dim d ON i.category = d.category GROUP BY i.category"
    )
    db, engine = _engine(tmp_path)
    try:
        column, row = _both(engine, sql)
    finally:
        db.close()
    # 'd' has no dim row, so both paths drop it.
    assert _same_rows(column, row)
    assert _same_rows(sorted(column, key=repr), [("a", 2), ("b", 2), ("c", 1)])
