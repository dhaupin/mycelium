"""PostgreSQL table functions and LATERAL table-function joins."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "table-functions.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="postgres")
    engine.execute("CREATE TABLE authors (id TEXT PRIMARY KEY, name TEXT, tags TEXT)")
    engine.execute(
        "INSERT INTO authors VALUES ('a1', 'Ada', '[\"x\", \"y\"]')"
    )
    engine.execute("INSERT INTO authors VALUES ('a2', 'Grace', '[]')")
    engine.execute("INSERT INTO authors VALUES ('a3', 'Linus', '[\"z\"]')")
    try:
        yield engine
    finally:
        db.close()


def test_generate_series_and_ordinality(engine):
    assert engine.execute(
        "SELECT n FROM generate_series(1, 3) AS g(n) ORDER BY n"
    ).rows == ((1,), (2,), (3,))
    assert engine.execute(
        "SELECT n FROM generate_series(3, 1, -1) AS g(n) ORDER BY n"
    ).rows == ((1,), (2,), (3,))
    assert engine.execute(
        "SELECT n, ord FROM generate_series(10, 20, 5) "
        "WITH ORDINALITY AS g(n, ord) ORDER BY n"
    ).rows == ((10, 1), (15, 2), (20, 3))
    assert engine.execute("SELECT * FROM generate_series(1, 2)").rows == (
        (1,),
        (2,),
    )


def test_unnest_and_json_table_functions(engine):
    assert engine.execute(
        "SELECT x FROM unnest('[\"a\", \"b\"]') AS u(x) ORDER BY x"
    ).rows == (("a",), ("b",))
    assert engine.execute(
        "SELECT value FROM jsonb_array_elements('[\"a\", 2]') AS x(value)"
    ).rows == (("a",), (2,))
    assert engine.execute(
        "SELECT value FROM jsonb_array_elements_text('[1, 2]') AS x(value) "
        "ORDER BY value"
    ).rows == (("1",), ("2",))
    assert engine.execute(
        "SELECT k, v FROM jsonb_each('{\"a\": 1, \"b\": 2}') AS e(k, v) "
        "ORDER BY k"
    ).rows == (("a", 1), ("b", 2))
    assert engine.execute(
        "SELECT k FROM jsonb_object_keys('{\"a\": 1, \"b\": 2}') AS e(k) "
        "ORDER BY k"
    ).rows == (("a",), ("b",))
    assert engine.execute(
        "SELECT v FROM regexp_split_to_table('a,b,c', ',') AS s(v)"
    ).rows == (("a",), ("b",), ("c",))


def test_lateral_table_function_uses_left_row(engine):
    assert engine.execute(
        "SELECT a.id, x.value FROM authors AS a "
        "CROSS JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value) "
        "ORDER BY a.id, x.value"
    ).rows == (("a1", "x"), ("a1", "y"), ("a3", "z"))


def test_left_lateral_table_function_keeps_empty_array(engine):
    assert engine.execute(
        "SELECT a.id, x.value FROM authors AS a "
        "LEFT JOIN LATERAL jsonb_array_elements_text(a.tags) AS x(value) "
        "ON true ORDER BY a.id, x.value"
    ).rows == (
        ("a1", "x"),
        ("a1", "y"),
        ("a2", None),
        ("a3", "z"),
    )


def test_table_function_errors(engine):
    with pytest.raises(SQLError, match="step must not be zero"):
        engine.execute("SELECT * FROM generate_series(1, 3, 0)")
    with pytest.raises(SQLError, match="requires a JSON array"):
        engine.execute("SELECT * FROM jsonb_array_elements('{}')")
    with pytest.raises(SQLError, match="aliases were specified"):
        engine.execute(
            "SELECT * FROM jsonb_each('{\"a\": 1}') AS e(only_one)"
        )


def test_table_functions_are_postgres_only(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "table-functions-mysql.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="mysql")
        with pytest.raises(SQLSyntaxError, match="table functions"):
            engine.execute("SELECT * FROM generate_series(1, 2)")
    finally:
        db.close()


def test_implicit_cross_join_between_tables(engine):
    assert engine.execute(
        "SELECT a.id, b.id FROM authors a, authors b ORDER BY a.id, b.id"
    ).rows == (
        ("a1", "a1"),
        ("a1", "a2"),
        ("a1", "a3"),
        ("a2", "a1"),
        ("a2", "a2"),
        ("a2", "a3"),
        ("a3", "a1"),
        ("a3", "a2"),
        ("a3", "a3"),
    )
    assert engine.execute(
        "SELECT count(*) FROM authors a, authors b"
    ).rows == ((9,),)
    assert engine.execute(
        "SELECT a.id, b.id FROM authors a, authors b "
        "WHERE a.name = 'Ada' ORDER BY b.id"
    ).rows == (("a1", "a1"), ("a1", "a2"), ("a1", "a3"))


def test_implicit_cross_join_chains_three_items(engine):
    assert engine.execute(
        "SELECT count(*) FROM authors a, authors b, generate_series(1, 2) AS g(n)"
    ).rows == ((18,),)
    assert engine.execute(
        "SELECT a.id, b.id, g.n FROM authors a, authors b, "
        "generate_series(1, 2) AS g(n) "
        "WHERE a.id = 'a1' AND b.id = 'a2' ORDER BY g.n"
    ).rows == (("a1", "a2", 1), ("a1", "a2", 2))


def test_implicit_cross_join_with_table_function(engine):
    assert engine.execute(
        "SELECT a.id, g.n FROM authors a, generate_series(1, 2) AS g(n) "
        "WHERE a.id = 'a1' ORDER BY g.n"
    ).rows == (("a1", 1), ("a1", 2))
    assert engine.execute(
        "SELECT a.id, x.value FROM authors a, "
        "jsonb_array_elements_text(a.tags) AS x(value) ORDER BY a.id, x.value"
    ).rows == (("a1", "x"), ("a1", "y"), ("a3", "z"))


def test_implicit_cross_join_order_and_limit(engine):
    assert engine.execute(
        "SELECT a.id FROM authors a, authors b ORDER BY a.id, b.id LIMIT 4"
    ).rows == (("a1",), ("a1",), ("a1",), ("a2",))


def test_implicit_cross_join_keeps_the_generator_cap(engine):
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT count(*) FROM authors a, generate_series(1, 1000001) AS g(n)"
        )
    assert error.value.code == "54000"


def test_json_each_spellings(engine):
    assert engine.execute(
        "SELECT key, value FROM json_each('{\"a\": 1, \"b\": 2}') ORDER BY key"
    ).rows == (("a", 1), ("b", 2))
    assert engine.execute(
        "SELECT key, value FROM json_each_text('{\"a\": 1}')"
    ).rows == (("a", "1"),)
    assert engine.execute(
        "SELECT json_object_keys FROM json_object_keys('{\"z\": 1}')"
    ).rows == (("z",),)
    with pytest.raises(SQLError, match="requires a JSON object"):
        engine.execute("SELECT * FROM json_each('[1, 2]')")


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_implicit_cross_join_is_shared_grammar(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"table-functions-{dialect}-comma.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        db.put("a", [1, 0, 0, 0], {"t": "x"})
        db.put("b", [0, 1, 0, 0], {"t": "y"})
        engine = Engine(db, Catalog.from_store(db), dialect=dialect)
        assert engine.execute(
            "SELECT count(*) FROM documents x, documents y"
        ).rows == ((4,),)
    finally:
        db.close()
