"""The column aggregate path must answer exactly what the row path answers."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine

ROWS = [
    ("a", {"tenant": "t1", "n": 5, "x": 1.5}),
    ("b", {"tenant": "t1", "n": 7, "x": 2.25}),
    ("c", {"tenant": "t2", "n": 5, "x": None}),
    ("d", {"tenant": "t2", "n": 9}),
    ("e", {"tenant": "t3", "n": 1, "x": 4.0}),
    ("f", {"tenant": "t1", "n": 5, "x": 0.5}),
]


def _engine(tmp_path, rows=ROWS, name="agg.npz", dialect=None):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    for key, payload in rows:
        vector = [0.0, 0.0, 0.0, 0.0]
        vector[ord(key[0]) % 4] = 1.0
        db.put(key, vector, payload)
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    return db, Engine(db, catalog, dialect=dialect)


def _both(engine, sql, params=None):
    """Return the column-path result and the row-path result for one query."""
    column = engine.execute(sql, params=params)
    original = Engine._column_group_aggregate
    Engine._column_group_aggregate = lambda *args, **kwargs: None
    try:
        row = engine.execute(sql, params=params)
    finally:
        Engine._column_group_aggregate = original
    # The posting fast paths emit lists and the row path emits tuples; both are
    # accepted at the Result edge, so compare values, not containers.
    return [tuple(item) for item in column.rows], [
        tuple(item) for item in row.rows
    ]


@pytest.fixture()
def engine(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        yield engine
    finally:
        db.close()


SHAPES = [
    "SELECT tenant, count(*), sum(n), avg(n), min(x), max(x) "
    "FROM documents GROUP BY tenant ORDER BY tenant",
    "SELECT tenant, count(*), avg(n) FROM documents GROUP BY tenant",
    "SELECT tenant, n, count(*) FROM documents GROUP BY tenant, n ORDER BY tenant, n",
    "SELECT count(*), sum(n), avg(x), min(n), max(n) FROM documents",
    "SELECT tenant, count(x), count(n) FROM documents GROUP BY tenant ORDER BY tenant",
    "SELECT tenant, sum(n) AS total FROM documents GROUP BY tenant ORDER BY total DESC",
    "SELECT tenant, count(*) FROM documents GROUP BY tenant ORDER BY count(*) DESC LIMIT 2",
    "SELECT tenant, count(*) FROM documents GROUP BY tenant ORDER BY tenant LIMIT 2 OFFSET 1",
    "SELECT tenant, count(*) FROM documents WHERE tenant = 't1' GROUP BY tenant",
    "SELECT tenant, count(*), sum(n) FROM documents WHERE n > 4 GROUP BY tenant "
    "ORDER BY tenant",
    "SELECT tenant, count(*) FROM documents WHERE tenant IN ('t1', 't3') "
    "GROUP BY tenant ORDER BY tenant",
    "SELECT tenant, count(*) FROM documents WHERE n >= 5 AND n < 9 "
    "GROUP BY tenant ORDER BY tenant",
    "SELECT tenant, count(*) FROM documents WHERE x IS NOT NULL GROUP BY tenant "
    "ORDER BY tenant",
    "SELECT tenant, count(*) FROM documents WHERE tenant <> 't1' GROUP BY tenant "
    "ORDER BY tenant",
    "SELECT tenant, count(*) FROM documents WHERE tenant = 't1' OR tenant = 't3' "
    "GROUP BY tenant ORDER BY tenant",
    "SELECT count(*), sum(n), avg(n), min(n), max(n) FROM documents "
    "WHERE tenant = 'none'",
    "SELECT count(*), sum(n) FROM documents WHERE n > 1000",
]


@pytest.mark.parametrize("sql", SHAPES)
def test_column_path_matches_row_path(engine, sql):
    column, row = _both(engine, sql)
    assert column == row


# An ungrouped aggregate can be answered by the older scalar fast path before
# the column path is asked, so only the grouped shapes must use the columns.
COLUMN_SHAPES = [sql for sql in SHAPES if "GROUP BY" in sql]


def _column_path_used(engine, sql, params=None):
    original = Engine._column_group_aggregate
    seen = []

    def wrapper(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        seen.append(result is not None)
        return result

    Engine._column_group_aggregate = wrapper
    try:
        engine.execute(sql, params=params)
    finally:
        Engine._column_group_aggregate = original
    return seen


@pytest.mark.parametrize("sql", COLUMN_SHAPES)
def test_column_path_is_used(engine, sql):
    assert _column_path_used(engine, sql) == [True]


def test_column_path_matches_row_path_after_writes(engine):
    sql = "SELECT tenant, count(*), sum(n) FROM documents GROUP BY tenant ORDER BY tenant"
    first, _ = _both(engine, sql)
    db = engine.db
    db.put("g", [1.0, 0.0, 0.0, 0.0], {"tenant": "t4", "n": 2})
    db.delete("a")
    column, row = _both(engine, sql)
    assert column == row
    assert column != first


def test_mixed_kind_column_falls_back(tmp_path):
    rows = [
        ("a", {"tenant": "t1", "n": 5}),
        ("b", {"tenant": "t1", "n": "seven"}),
    ]
    db, engine = _engine(tmp_path, rows, name="mixed.npz")
    try:
        # ``sum`` over a mixed column is the row path's business and raises
        # there, so pin the fallback with a presence aggregate.
        column, row = _both(
            engine, "SELECT tenant, count(*), count(n) FROM documents GROUP BY tenant"
        )
        assert column == row
    finally:
        db.close()


def test_two_spellings_of_one_field_fall_back(tmp_path):
    rows = [
        ("a", {"tenant": "t1", "n": 5}),
        ("b", {"tenant": "t1", "N": 7}),
    ]
    db, engine = _engine(tmp_path, rows, name="spelling.npz")
    try:
        column, row = _both(
            engine, "SELECT tenant, count(*), sum(n) FROM documents GROUP BY tenant"
        )
        assert column == row
    finally:
        db.close()


def test_empty_match_answers_one_null_row(engine):
    result = engine.execute(
        "SELECT count(*), sum(n), avg(n), min(n), max(n) FROM documents "
        "WHERE tenant = 'none'"
    )
    assert [tuple(row) for row in result.rows] == [(0, None, None, None, None)]


def test_group_with_no_values_answers_null_sum(tmp_path):
    rows = [
        ("a", {"tenant": "t1", "n": None}),
        ("b", {"tenant": "t1", "n": None}),
        ("c", {"tenant": "t2", "n": 3}),
    ]
    db, engine = _engine(tmp_path, rows, name="nulls.npz")
    try:
        column, row = _both(
            engine,
            "SELECT tenant, count(*), count(n), sum(n), avg(n), min(n) "
            "FROM documents GROUP BY tenant ORDER BY tenant",
        )
        assert column == row
        assert column[0] == ("t1", 2, 0, None, None, None)
    finally:
        db.close()


def test_float_sums_match_the_row_path_exactly(tmp_path):
    import numpy as np

    rng = np.random.default_rng(11)
    rows = [
        (
            f"k{index:05d}",
            {
                "tenant": f"t{index % 7}",
                "bucket": index % 5,
                "amount": float(rng.uniform(0.0, 1000.0)),
            },
        )
        for index in range(2000)
    ]
    db, engine = _engine(tmp_path, rows, name="floats.npz")
    try:
        for sql in (
            "SELECT tenant, sum(amount), avg(amount), min(amount), max(amount) "
            "FROM documents GROUP BY tenant ORDER BY tenant",
            "SELECT tenant, bucket, sum(amount), count(*) FROM documents "
            "GROUP BY tenant, bucket ORDER BY tenant, bucket",
        ):
            column, row = _both(engine, sql)
            # Accumulation order matters for float sums, so this comparison is
            # exact rather than rounded.
            assert column == row
    finally:
        db.close()


def test_text_extremes_fall_back(tmp_path):
    rows = [
        ("a", {"tenant": "t1", "label": "alpha"}),
        ("b", {"tenant": "t1", "label": "beta"}),
    ]
    db, engine = _engine(tmp_path, rows, name="text.npz")
    try:
        sql = "SELECT tenant, min(label), max(label) FROM documents GROUP BY tenant"
        column, row = _both(engine, sql)
        assert column == row
    finally:
        db.close()


def test_prefixed_table_matches_row_path(tmp_path):
    db, engine = _engine(tmp_path, name="tables.npz", dialect="sqlite")
    try:
        engine.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, category TEXT NOT NULL, "
            "qty INTEGER NOT NULL, price REAL NOT NULL)"
        )
        for index, (category, qty, price) in enumerate(
            [("a", 1, 1.5), ("b", 2, 2.5), ("a", 3, 3.5), ("b", 4, 4.5)]
        ):
            engine.execute(
                "INSERT INTO items (id, category, qty, price) VALUES (?, ?, ?, ?)",
                params=[f"k{index}", category, qty, price],
            )
        for sql in (
            "SELECT category, count(*), sum(qty), avg(price) FROM items "
            "GROUP BY category ORDER BY category",
            "SELECT count(*), sum(qty), avg(price) FROM items WHERE qty > 1",
        ):
            column, row = _both(engine, sql)
            assert column == row
    finally:
        db.close()


def test_mysql_text_group_key_falls_back(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "mysql.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1.0, 0.0, 0.0, 0.0], {"tenant": "t1", "n": 5})
    catalog = Catalog.from_store(db, table="documents", key="id", vector="embedding")
    try:
        engine = Engine(db, catalog, dialect="mysql")
        column, row = _both(
            engine, "SELECT tenant, count(*), avg(n) FROM documents GROUP BY tenant"
        )
        assert column == row
    finally:
        db.close()
