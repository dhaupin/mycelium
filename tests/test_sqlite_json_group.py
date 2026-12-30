"""SQLite `json_group_array` and `json_group_object` (T481).

The expected answers were measured on SQLite 3.46.1. `json_group_array` keeps
`NULL` elements and answers an empty array for an empty group;
`json_group_object` renders a `NULL` key as the empty string and an empty group
as an empty object. The engine returns JSON values, so a repeated key keeps the
last value where SQLite's text output repeats the pair.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "json-group.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(
        ["k1", "k2", "k3"],
        [[1.0, 0.0], [0.0, 1.0], [0.5, 0.5]],
        [{"n": 1, "tag": "x"}, {"n": 2, "tag": "x"}, {"n": 3, "tag": None}],
    )
    built = Engine(db, Catalog.from_store(db, table="t", key="id", vector="v"), dialect="sqlite")
    try:
        yield built
    finally:
        db.close()


def test_json_group_array_collects_values(engine):
    assert engine.execute("SELECT json_group_array(n) FROM t").rows == (
        ([1, 2, 3],),
    )


def test_json_group_array_keeps_null_and_answers_an_empty_array(engine):
    assert engine.execute(
        "SELECT json_group_array(x) FROM (VALUES (1), (NULL), (2)) AS v(x)"
    ).rows == (([1, None, 2],),)
    assert engine.execute(
        "SELECT json_group_array(x) FROM (VALUES (1)) AS v(x) WHERE 0"
    ).rows == (([],),)


def test_json_group_array_supports_distinct_order_and_filter(engine):
    assert engine.execute(
        "SELECT json_group_array(DISTINCT tag) FROM t"
    ).rows == ((["x", None],),)
    assert engine.execute(
        "SELECT json_group_array(n ORDER BY n DESC) FROM t"
    ).rows == (([3, 2, 1],),)
    assert engine.execute(
        "SELECT json_group_array(n) FILTER (WHERE n > 1) FROM t"
    ).rows == (([2, 3],),)


def test_json_group_array_per_group(engine):
    assert engine.execute(
        "SELECT tag, json_group_array(n) FROM t GROUP BY tag ORDER BY tag"
    ).rows == ((None, [3]), ("x", [1, 2]))


def test_json_group_object_pairs_keys_and_values(engine):
    assert engine.execute(
        "SELECT json_group_object(id, n) FROM t"
    ).rows == (({"k1": 1, "k2": 2, "k3": 3},),)


def test_json_group_object_null_key_empty_group_and_repeat(engine):
    assert engine.execute(
        "SELECT json_group_object(k, v) FROM (VALUES (NULL, 1), ('x', 2)) AS o(k, v)"
    ).rows == (({"": 1, "x": 2},),)
    assert engine.execute(
        "SELECT json_group_object(k, v) FROM (VALUES ('a', 1)) AS o(k, v) WHERE 0"
    ).rows == (({},),)
    assert engine.execute(
        "SELECT json_group_object(k, v) FROM (VALUES ('a', 1), ('a', 2)) AS o(k, v)"
    ).rows == (({"a": 2},),)


def test_json_group_object_supports_distinct_and_order(engine):
    # DISTINCT keys the whole (key, value) pair, so both "x" pairs survive and
    # the object keeps the later value.
    assert engine.execute(
        "SELECT json_group_object(DISTINCT tag, n) FROM t"
    ).rows == (({"x": 2, "": 3},),)
    assert engine.execute(
        "SELECT json_group_object(DISTINCT tag, 1) FROM t"
    ).rows == (({"x": 1, "": 1},),)
    assert engine.execute(
        "SELECT json_group_object(id, n ORDER BY id DESC) FROM t"
    ).rows == (({"k3": 3, "k2": 2, "k1": 1},),)


def test_json_group_argument_counts_are_checked(engine):
    for sql in (
        "SELECT json_group_array() FROM t",
        "SELECT json_group_array(n, n) FROM t",
        "SELECT json_group_object(n) FROM t",
        "SELECT json_group_object(n, n, n) FROM t",
    ):
        with pytest.raises(SQLError) as error:
            engine.execute(sql)
        assert error.value.code == "42883", sql


def test_json_group_needs_an_aggregate_query(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT id FROM t WHERE json_group_array(n) > 1")
    assert error.value.code == "42803"
    # An unknown column is reported before the aggregate context, as it is for
    # `sum(n)` with no FROM item.
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT json_group_array(n)")
    assert error.value.code == "42703"


def test_json_group_array_works_as_a_window_aggregate(engine):
    assert engine.execute(
        "SELECT json_group_array(n) OVER () FROM t ORDER BY id"
    ).rows == (([1, 2, 3],), ([1, 2, 3],), ([1, 2, 3],))


def test_json_group_object_is_not_a_window_function(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT json_group_object(id, n) OVER () FROM t")
    assert error.value.code == "0A000"


@pytest.mark.parametrize("dialect", ["postgres", "mysql"])
def test_json_group_is_sqlite_only(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"json-group-{dialect}.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(["k1"], [[1.0, 0.0]], [{"n": 1}])
    try:
        engine = Engine(db, Catalog.from_store(db, table="t", key="id", vector="v"), dialect=dialect)
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT json_group_array(n) FROM t")
        assert error.value.code == "42883"
    finally:
        db.close()
