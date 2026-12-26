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
    # PostgreSQL parses this and rejects it as a non-composite (42809); we
    # stop at parse time because a parenthesised expression is not retained.
    with pytest.raises(SQLSyntaxError):
        sql_engine.execute("SELECT (1 + 1).f1")


def test_field_access_on_a_table_row(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT (pairs).id FROM pairs ORDER BY id").rows == (
        ("p1",),
        ("p2",),
        ("p3",),
    )
    assert sql_engine.execute(
        "SELECT (p).a AS field FROM pairs p WHERE p.id = 'p3'"
    ).rows == ((2,),)
    result = sql_engine.execute("SELECT (pairs).note FROM pairs WHERE id = 'p1'")
    assert [column.name for column in result.columns] == ["note"]
    assert result.rows == (("one",),)
    assert sql_engine.execute(
        "WITH t AS (SELECT 1 AS a, 2 AS b) SELECT (t).b FROM t"
    ).rows == ((2,),)
    assert sql_engine.execute(
        "SELECT (s).b FROM (SELECT 5 AS b) s"
    ).rows == ((5,),)


def test_field_access_names_its_column(engine):
    sql_engine, _ = engine
    result = sql_engine.execute("SELECT (ROW(1, 2)).f2")
    assert [column.name for column in result.columns] == ["f2"]
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (ROW(1, 2)).f7")
    assert error.value.code == "42703"


def test_field_access_on_a_scalar_is_not_composite(engine):
    sql_engine, _ = engine
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (a).f1 FROM pairs")
    assert error.value.code == "42809"
    assert "not a composite type" in str(error.value)
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (note).x FROM pairs")
    assert error.value.code == "42809"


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


def test_json_build_object_and_array(engine):
    sql_engine, _ = engine
    assert sql_engine.execute(
        "SELECT json_build_object('a', 1, 'b', 'two')"
    ).rows == (('{"a":1,"b":"two"}',),)
    assert sql_engine.execute(
        "SELECT json_build_object('nest', json_build_array(1, NULL, ROW(1, 2)))"
    ).rows == (('{"nest":[1,null,{"f1":1,"f2":2}]}',),)
    assert sql_engine.execute("SELECT jsonb_build_array()").rows == (("[]",),)


def test_json_build_object_rejects_bad_arguments(engine):
    sql_engine, _ = engine
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT json_build_object('a', 1, 'b')")
    assert error.value.code == "22023"
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT json_build_object(NULL, 1)")
    assert error.value.code == "22004"


def test_row_to_json_uses_anonymous_field_names(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT ROW_TO_JSON(ROW(1, 'a', NULL))").rows == (
        ('{"f1":1,"f2":"a","f3":null}',),
    )
    assert sql_engine.execute("SELECT ROW_TO_JSON((1, 2))").rows == (
        ('{"f1":1,"f2":2}',),
    )


def test_row_to_json_uses_table_column_names(engine):
    sql_engine, _ = engine
    expected = (('{"id":"p1","a":1,"b":2,"note":"one"}',),)
    assert sql_engine.execute(
        "SELECT ROW_TO_JSON(pairs) FROM pairs WHERE id = 'p1'"
    ).rows == expected
    assert sql_engine.execute(
        "SELECT ROW_TO_JSON(p) FROM pairs p WHERE p.id = 'p1'"
    ).rows == expected
    assert sql_engine.execute("SELECT ROW_TO_JSON(pairs) FROM pairs ORDER BY id").rows == (
        ('{"id":"p1","a":1,"b":2,"note":"one"}',),
        ('{"id":"p2","a":1,"b":3,"note":"two"}',),
        ('{"id":"p3","a":2,"b":1,"note":"three"}',),
    )


def test_a_table_alias_alone_is_a_row(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT p FROM pairs p ORDER BY p.id").rows == (
        ("(p1,1,2,one)",),
        ("(p2,1,3,two)",),
        ("(p3,2,1,three)",),
    )


def test_json_agg(engine):
    sql_engine, _ = engine
    assert sql_engine.execute("SELECT json_agg(b) FROM pairs").rows == (("[2,3,1]",),)
    assert sql_engine.execute(
        "SELECT json_agg(b ORDER BY b DESC) FROM pairs"
    ).rows == (("[3,2,1]",),)
    assert sql_engine.execute(
        "SELECT json_agg(DISTINCT a) FROM pairs"
    ).rows == (("[1,2]",),)
    assert sql_engine.execute(
        "SELECT a, json_agg(b) FROM pairs GROUP BY a ORDER BY a"
    ).rows == ((1, "[2,3]"), (2, "[1]"))
    assert sql_engine.execute(
        "SELECT json_agg(ROW_TO_JSON(p)) FROM pairs p WHERE p.a = 2"
    ).rows == (('[{"id":"p3","a":2,"b":1,"note":"three"}]',),)


def test_json_agg_keeps_nulls(engine):
    sql_engine, _ = engine
    assert sql_engine.execute(
        "SELECT json_agg(note) FROM pairs WHERE id = 'p1'"
    ).rows == (('["one"]',),)
    sql_engine.execute("INSERT INTO pairs VALUES ('p4', 9, 9, NULL)")
    assert sql_engine.execute(
        "SELECT json_agg(note) FROM pairs WHERE a = 9"
    ).rows == (("[null]",),)


def test_window_json_and_array_aggregates(engine):
    sql_engine, _ = engine
    assert sql_engine.execute(
        "SELECT id, json_agg(b) OVER () AS all_b FROM pairs ORDER BY id"
    ).rows == (("p1", "[2,3,1]"), ("p2", "[2,3,1]"), ("p3", "[2,3,1]"))
    assert sql_engine.execute(
        "SELECT id, array_agg(b) OVER () AS all_b FROM pairs ORDER BY id"
    ).rows == (("p1", [2, 3, 1]), ("p2", [2, 3, 1]), ("p3", [2, 3, 1]))


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_json_row_functions_stay_postgres_only(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"row-json-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect=dialect)
        for statement in (
            "SELECT json_build_object('a', 1)",
            "SELECT ROW_TO_JSON(1)",
            "SELECT json_agg(1)",
        ):
            with pytest.raises(SQLError) as error:
                engine.execute(statement)
            assert error.value.code == "42883", statement
    finally:
        db.close()


def test_field_star_expands_a_row_constructor(engine):
    sql_engine, _ = engine
    result = sql_engine.execute("SELECT (ROW(1, 'a')).*")
    assert [column.name for column in result.columns] == ["f1", "f2"]
    assert result.rows == ((1, "a"),)
    assert sql_engine.execute(
        "SELECT (ROW(1, 2)).f2 AS second, (ROW(3, 4)).*"
    ).rows == ((2, 3, 4),)


def test_field_star_expands_a_table_row(engine):
    sql_engine, _ = engine
    plain = sql_engine.execute("SELECT pairs.* FROM pairs ORDER BY id")
    parenthesised = sql_engine.execute("SELECT (pairs).* FROM pairs ORDER BY id")
    assert parenthesised.rows == plain.rows
    assert [column.name for column in parenthesised.columns] == [
        column.name for column in plain.columns
    ]
    aliased = sql_engine.execute("SELECT (p).* FROM pairs p WHERE p.id = 'p3'")
    assert aliased.rows == sql_engine.execute(
        "SELECT * FROM pairs WHERE id = 'p3'"
    ).rows
    assert sql_engine.execute(
        "SELECT * FROM (SELECT (ROW(1, 2)).*) s"
    ).rows == ((1, 2),)


def test_field_star_rejections(engine):
    sql_engine, _ = engine
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (a).* FROM pairs")
    assert error.value.code == "42809"
    with pytest.raises(SQLError) as error:
        sql_engine.execute("SELECT (missing).* FROM pairs")
    assert error.value.code == "42P01"
    with pytest.raises(SQLSyntaxError, match="row expansion"):
        sql_engine.execute("SELECT (ROW(1, 2)).* AS pair")
    with pytest.raises(SQLSyntaxError, match="no fields"):
        sql_engine.execute("SELECT (ROW()).*")
    with pytest.raises(SQLSyntaxError):
        sql_engine.execute("SELECT (1 + 1)..*")


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_field_star_is_postgres_only(tmp_path, dialect):
    from mycelium_ext.adapters.sql.catalog import Catalog
    from mycelium_ext.adapters.sql.executor import Engine

    db = MyceliumDB.open(
        tmp_path / f"field-star-{dialect}.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect=dialect)
        with pytest.raises(SQLSyntaxError):
            engine.execute("SELECT (ROW(1, 2)).*")
    finally:
        db.close()
