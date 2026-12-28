"""PostgreSQL ordered-set aggregates (T465-SQL-9F19F).

`percentile_cont`, `percentile_disc`, and `mode` take their input through
`WITHIN GROUP (ORDER BY ...)`. The clause is PostgreSQL-only: MySQL and SQLite
answer `42601`. `Dialect.within_group` gates the syntax, and the statement check
runs before plan selection so an aggregate fast path cannot ignore the clause.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError, SQLSyntaxError
from mycelium_ext.adapters.sql.executor import Engine

ROWS = [
    ({"price": 10, "title": "alpha", "tenant": "t1"}),
    ({"price": 20, "title": "beta", "tenant": "t1"}),
    ({"price": 30, "title": "gamma", "tenant": "t2"}),
    ({"price": None, "title": "delta", "tenant": "t3"}),
]


def _engine(tmp_path, dialect="postgres"):
    db = MyceliumDB.open(
        tmp_path / "within.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2", "k3", "k4"],
        [[1.0, 0.0], [0.0, 1.0], [1.0, 1.0], [0.5, 0.5]],
        ROWS,
    )
    db.flush()
    engine = Engine(
        db,
        Catalog.from_store(db, table="t", key="id", vector="v"),
        dialect=dialect,
    )
    return db, engine


def _scalar(engine, sql, params=None):
    return engine.execute(sql, params).rows[0][0]


def _error(engine, sql, params=None):
    with pytest.raises((SQLError, SQLSyntaxError)) as caught:
        engine.execute(sql, params)
    return caught.value


def test_percentile_cont_interpolates(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price) FROM t",
        ) == pytest.approx(20.0)
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.25) WITHIN GROUP (ORDER BY price) FROM t",
        ) == pytest.approx(15.0)
        assert _scalar(
            engine,
            "SELECT percentile_cont(0) WITHIN GROUP (ORDER BY price) FROM t",
        ) == pytest.approx(10.0)
        assert _scalar(
            engine,
            "SELECT percentile_cont(1) WITHIN GROUP (ORDER BY price) FROM t",
        ) == pytest.approx(30.0)
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.375) WITHIN GROUP (ORDER BY price) FROM t",
        ) == pytest.approx(17.5)
    finally:
        db.close()


def test_percentile_cont_accepts_a_fraction_array(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        rows = engine.execute(
            "SELECT percentile_cont(ARRAY[0.0, 0.5, 1.0])"
            " WITHIN GROUP (ORDER BY price) AS qs FROM t"
        ).rows
        assert list(rows[0][0]) == pytest.approx([10.0, 20.0, 30.0])
    finally:
        db.close()


def test_percentile_disc_returns_an_input_value(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine,
            "SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY price) FROM t",
        ) == 20
        assert _scalar(
            engine,
            "SELECT percentile_disc(0.1) WITHIN GROUP (ORDER BY price) FROM t",
        ) == 10
        assert _scalar(
            engine,
            "SELECT percentile_disc(0.99) WITHIN GROUP (ORDER BY title) FROM t",
        ) == "gamma"
    finally:
        db.close()


def test_mode_picks_the_most_frequent_value(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine, "SELECT mode() WITHIN GROUP (ORDER BY tenant) FROM t"
        ) == "t1"
        # Every title appears once, so the first value in sort order wins.
        assert _scalar(
            engine, "SELECT mode() WITHIN GROUP (ORDER BY title) FROM t"
        ) == "alpha"
    finally:
        db.close()


def test_nulls_and_empty_groups_answer_null(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price)"
            " FROM t WHERE price > 100",
        ) is None
        assert _scalar(
            engine,
            "SELECT mode() WITHIN GROUP (ORDER BY price) FROM t WHERE FALSE",
        ) is None
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price)"
            " FILTER (WHERE FALSE) FROM t",
        ) is None
        assert _scalar(
            engine,
            "SELECT percentile_cont(NULL) WITHIN GROUP (ORDER BY price) FROM t",
        ) is None
    finally:
        db.close()


def test_within_group_order_direction_and_filter(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price DESC)"
            " FROM t",
        ) == pytest.approx(20.0)
        assert _scalar(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price)"
            " FILTER (WHERE price > 15) FROM t",
        ) == pytest.approx(25.0)
    finally:
        db.close()


def test_within_group_inside_group_by_and_having(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        rows = [
            tuple(row)
            for row in engine.execute(
                "SELECT tenant, percentile_cont(0.5) WITHIN GROUP (ORDER BY price)"
                " FROM t GROUP BY tenant ORDER BY tenant"
            ).rows
        ]
        assert rows[:2] == [("t1", pytest.approx(15.0)), ("t2", pytest.approx(30.0))]
        assert rows[2] == ("t3", None)
        groups = [
            tuple(row)
            for row in engine.execute(
                "SELECT tenant FROM t GROUP BY tenant"
                " HAVING percentile_cont(0.5) WITHIN GROUP (ORDER BY price) > 25"
            ).rows
        ]
        assert groups == [("t2",)]
    finally:
        db.close()


def test_within_group_accepts_parameters(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        assert _scalar(
            engine,
            "SELECT percentile_cont($1) WITHIN GROUP (ORDER BY price) FROM t",
            [0.5],
        ) == pytest.approx(20.0)
    finally:
        db.close()


def test_within_group_errors(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        missing = _error(engine, "SELECT percentile_cont(0.5) FROM t")
        assert missing.code == "42883"
        assert "WITHIN GROUP" in str(missing)
        not_ordered = _error(
            engine, "SELECT count(*) WITHIN GROUP (ORDER BY price) FROM t"
        )
        assert not_ordered.code == "42809"
        distinct = _error(
            engine,
            "SELECT percentile_cont(DISTINCT 0.5) WITHIN GROUP (ORDER BY price)"
            " FROM t",
        )
        assert distinct.code == "0A000"
        out_of_range = _error(
            engine,
            "SELECT percentile_cont(1.5) WITHIN GROUP (ORDER BY price) FROM t",
        )
        assert out_of_range.code == "22003"
        text_fraction = _error(
            engine,
            "SELECT percentile_cont('half') WITHIN GROUP (ORDER BY price) FROM t",
        )
        assert text_fraction.code == "42883"
        column_argument = _error(
            engine,
            "SELECT percentile_cont(price) WITHIN GROUP (ORDER BY price) FROM t",
        )
        assert column_argument.code == "42803"
        two_keys = _error(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price, title)"
            " FROM t",
        )
        assert two_keys.code == "42883"
        text_values = _error(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY title) FROM t",
        )
        assert text_values.code == "42883"
        windowed = _error(
            engine,
            "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price) OVER ()"
            " FROM t",
        )
        assert windowed.code == "0A000"
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_within_group_is_postgres_only(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect=dialect)
    try:
        with pytest.raises(SQLSyntaxError) as caught:
            engine.execute(
                "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY price) FROM t"
            )
        assert "WITHIN GROUP" in str(caught.value)
        assert engine.execute("SELECT count(*) FROM t").rows == ((4,),)
    finally:
        db.close()
