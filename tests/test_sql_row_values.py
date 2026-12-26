"""PostgreSQL row values: constructors, fields, comparison, and the storage gate."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "row-values.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="postgres")
    engine.execute("CREATE TABLE pairs (id TEXT PRIMARY KEY, a INT, b INT, note TEXT)")
    engine.execute("INSERT INTO pairs VALUES ('p1', 1, 2, 'one')")
    engine.execute("INSERT INTO pairs VALUES ('p2', 1, 3, 'two')")
    engine.execute("INSERT INTO pairs VALUES ('p3', 2, 1, 'three')")
    try:
        yield engine, db
    finally:
        db.close()


def test_constructors_render_as_record_text(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT ROW(1, 'a')").rows == (("(1,a)",),)
    assert sql_engine.execute("SELECT (1, 2)").rows == (("(1,2)",),)
    assert sql_engine.execute("SELECT ROW()").rows == (("()",),)
    assert sql_engine.execute("SELECT ROW(1, NULL, 'a')").rows == (("(1,,a)",),)


def test_field_access(engine):
    sql_engine, _ = engine
    assert sql_engine.execute(
        "SELECT (ROW(1, 2)).f1 AS first, (ROW(1, 2)).f2 AS second"
    ).rows == ((1, 2),)
    assert sql_engine.execute("SELECT ROW(7, 8).f2 AS second").rows == ((8,),)
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (ROW(1, 2)).f9")
    assert error.value.code == "42703"
    # Field access only parses on a row constructor, as in PostgreSQL.
    with pytest.raises(SQLSyntaxError):
        sql_engine.execute("SELECT (1 + 1).f1")


def test_equality_and_ordering_are_lexicographic(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT (1, 2) = (1, 2) AS eq").rows == ((True,),)
    assert sql_engine.execute("SELECT (1, 2) = (1, 3) AS eq").rows == ((False,),)
    assert sql_engine.execute("SELECT (1, 2) <> (1, 3) AS ne").rows == ((True,),)
    assert sql_engine.execute("SELECT (1, 3) > (1, 2) AS gt").rows == ((True,),)
    assert sql_engine.execute("SELECT (2, 0) > (1, 9) AS gt").rows == ((True,),)
    assert sql_engine.execute("SELECT (1, 2) <= (1, 2) AS le").rows == ((True,),)
    assert sql_engine.execute("SELECT (1, 2) < (1, 2) AS lt").rows == ((False,),)
    assert sql_engine.execute("SELECT (1, 2) >= (1, 3) AS ge").rows == ((False,),)


def test_null_in_a_row_makes_the_comparison_unknown(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT (1, NULL) = (1, 2) AS eq").rows == ((None,),)
    assert sql_engine.execute("SELECT (1, NULL) < (2, 2) AS lt").rows == ((True,),)
    assert sql_engine.execute("SELECT (2, NULL) < (1, 2) AS lt").rows == ((False,),)


def test_arity_and_type_mismatch(engine):
    sql_engine, _ = engine
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (1, 2) = (1, 2, 3)")
    assert error.value.code == "42601"
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT ROW(1, 2) = 1")
    assert error.value.code == "42804"


def test_row_values_in_where_in_order_and_distinct(engine):
    sql_engine, _ = engine
    assert sql_engine.execute(
        "SELECT id FROM pairs WHERE (a, b) = (1, 3)"
    ).rows == (("p2",),)
    assert sql_engine.execute(
        "SELECT id FROM pairs WHERE (a, b) > (1, 2) ORDER BY id"
    ).rows == (("p2",), ("p3",))
    assert sql_engine.execute(
        "SELECT id FROM pairs WHERE (a, b) IN ((1, 2), (9, 9))"
    ).rows == (("p1",),)
    assert sql_engine.execute(
        "SELECT id FROM pairs ORDER BY (a, b) DESC"
    ).rows == (("p3",), ("p2",), ("p1",))
    assert sql_engine.execute(
        "SELECT DISTINCT (a, b) FROM pairs ORDER BY (a, b)"
    ).rows == (("(1,2)",), ("(1,3)",), ("(2,1)",))


def test_a_row_is_never_stored(engine):
    sql_engine, db = engine
    statements = [
        "INSERT INTO pairs VALUES (ROW(1, 2), 1, 2, 'bad')",
        "INSERT INTO pairs VALUES ('p9', ROW(1, 2), 2, 'bad')",
        "INSERT INTO pairs VALUES ('p9', 1, 2, ROW(1, 2))",
        "INSERT INTO pairs (id, a) VALUES ('p9', 1), ('p10', ROW(1, 2))",
        "UPDATE pairs SET a = ROW(1, 2) WHERE id = 'p1'",
        "UPDATE pairs SET note = ROW(1, 2) WHERE id = 'p1'",
    ]
    for statement in statements:
        with pytest.raises(SQLError) as error:
            sql_engine.execute(statement)
        assert error.value.code == "42804", statement
    assert sql_engine.execute("SELECT count(*) FROM pairs").rows == ((3,),)
    with pytest.raises(KeyError):
        db.get("pairs\x1fp9")


def test_a_row_is_not_an_array_element_or_a_numeric_cast(engine):
    sql_engine, _ = engine
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT ARRAY[ROW(1, 2)]")
    assert error.value.code == "42804"
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT ROW(1, 2)::int")
    assert error.value.code == "42804"


def test_text_cast_renders_record_text(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT (1, 2)::text AS rendered").rows == (
        ("(1,2)",),
    )
    assert sql_engine.execute("SELECT ROW(1, 'a')::text AS rendered").rows == (
        ("(1,a)",),
    )


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_row_values_stay_postgres_only(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"row-values-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect=dialect)
        with pytest.raises(SQLSyntaxError, match="ROW constructors"):
            engine.execute("SELECT ROW(1, 2)")
        with pytest.raises(SQLSyntaxError, match="row values"):
            engine.execute("SELECT (1, 2)")
    finally:
        db.close()
