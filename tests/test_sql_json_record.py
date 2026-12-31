"""T483: `json_to_record[set]` with typed column lists and array `json_object`.

The deferred half of T481. PostgreSQL reads a JSON object into a record whose
column definition list types each field, and builds `json_object` from one
alternating array or two parallel arrays. Both are measured against real
PostgreSQL behaviour: a missing key and a JSON null are SQL NULL, a JSON string
converts through the target type, and a value that cannot convert refuses with
the type's own SQLSTATE.
"""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture()
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "json-record.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1.0, 0.0], {"n": 1})
    db.put("b", [0.0, 1.0], {"n": 2})
    try:
        yield Engine(
            db,
            Catalog.from_store(db, table="t", key="id", vector="v"),
            dialect="postgres",
        )
    finally:
        db.close()


def _rows(engine, sql):
    return [tuple(row) for row in engine.execute(sql).rows]


def _columns(engine, sql):
    return [column.name for column in engine.execute(sql).columns]


def _error(engine, sql):
    with pytest.raises(SQLError) as caught:
        engine.execute(sql)
    return caught.value


def test_a_typed_column_list_reads_each_field(engine):
    sql = (
        "SELECT * FROM json_to_recordset("
        "'[{\"id\":\"a\",\"n\":1,\"tags\":[\"x\",\"y\"],\"meta\":{\"k\":2}},"
        "{\"id\":\"b\"}]') AS t(id text, n int, tags text[], meta jsonb)"
    )
    assert _columns(engine, sql) == ["id", "n", "tags", "meta"]
    assert _rows(engine, sql) == [("a", 1, ["x", "y"], {"k": 2}), ("b", None, None, None)]


def test_a_missing_key_and_a_json_null_are_sql_null(engine):
    sql = (
        "SELECT * FROM json_to_record("
        "'{\"id\":\"a\",\"gone\":null,\"extra\":1}') "
        "AS t(id text, gone text, missing int)"
    )
    assert _rows(engine, sql) == [("a", None, None)]


def test_json_to_record_answers_exactly_one_row(engine):
    sql = "SELECT * FROM json_to_record('{\"n\":1}') AS t(n int)"
    assert _rows(engine, sql) == [(1,)]


def test_a_json_string_converts_through_the_target_type(engine):
    sql = (
        "SELECT * FROM json_to_recordset("
        "'[{\"i\":\"7\",\"f\":\"2.5\",\"b\":\"yes\"}]') "
        "AS t(i int, f double precision, b boolean)"
    )
    assert _rows(engine, sql) == [(7, 2.5, True)]


def test_a_boolean_number_fits_a_boolean_column(engine):
    sql = "SELECT * FROM json_to_recordset('[{\"b\":1}]') AS t(b boolean)"
    assert _rows(engine, sql) == [(True,)]


def test_an_object_fits_text_as_json_text(engine):
    sql = "SELECT * FROM json_to_recordset('[{\"a\":{\"b\":1}}]') AS t(a text)"
    assert _rows(engine, sql) == [('{"b":1}',)]


def test_an_array_column_keeps_element_types(engine):
    sql = "SELECT * FROM json_to_recordset('[{\"a\":[1,\"2\"]}]') AS t(a int[])"
    assert _rows(engine, sql) == [([1, 2],)]


def test_ordinality_comes_before_the_alias(engine):
    sql = (
        "SELECT * FROM json_to_recordset('[{\"n\":1},{\"n\":2}]') "
        "WITH ORDINALITY AS t(n int)"
    )
    assert _columns(engine, sql) == ["n", "ordinality"]
    assert _rows(engine, sql) == [(1, 1), (2, 2)]


def test_the_record_joins_like_any_table_function(engine):
    sql = (
        "SELECT x.n, t.id FROM json_to_recordset('[{\"n\":1}]') AS x(n int) "
        "JOIN t ON t.id = 'a'"
    )
    assert _rows(engine, sql) == [(1, "a")]


def test_a_lateral_call_reads_the_outer_row(engine):
    sql = (
        "SELECT x.id, x.n FROM t AS d CROSS JOIN LATERAL "
        "json_to_recordset(json_build_array(json_build_object('id', d.id))) "
        "AS x(id text, n int) ORDER BY x.id"
    )
    assert _rows(engine, sql) == [("a", None), ("b", None)]


def test_rows_from_accepts_a_column_definition_list(engine):
    sql = (
        "SELECT * FROM ROWS FROM (json_to_recordset('[{\"n\":1},{\"n\":2}]') "
        "AS (n int))"
    )
    assert _columns(engine, sql) == ["n"]
    assert _rows(engine, sql) == [(1,), (2,)]
    zipped = (
        "SELECT * FROM ROWS FROM (json_to_recordset('[{\"n\":1},{\"n\":2}]') "
        "AS (n int), generate_series(1, 2)) AS r(n, g)"
    )
    assert _rows(engine, zipped) == [(1, 1), (2, 2)]


def test_a_parameter_supplies_the_document(engine):
    sql = "SELECT * FROM json_to_recordset($1) AS t(n int)"
    assert [tuple(row) for row in engine.execute(sql, ["[{\"n\":5}]"]).rows] == [
        (5,)
    ]


def test_a_null_argument_is_a_null_row_or_an_empty_set(engine):
    assert _rows(engine, "SELECT * FROM json_to_record(NULL) AS t(n int)") == [
        (None,)
    ]
    assert _rows(engine, "SELECT * FROM json_to_recordset(NULL) AS t(n int)") == []


def test_the_column_definition_list_is_required(engine):
    error = _error(engine, "SELECT * FROM json_to_recordset('[{\"n\":1}]')")
    assert error.code == "42601"
    assert "column definition list" in str(error)
    # The same call in a projection cannot carry a list either.
    assert _error(engine, "SELECT json_to_record('{}')").code == "42601"


def test_a_duplicate_column_name_is_refused(engine):
    error = _error(
        engine, "SELECT * FROM json_to_recordset('[{\"n\":1}]') AS t(n int, n text)"
    )
    assert error.code == "42701"
    assert 'column "n" specified more than once' in str(error)


def test_an_unknown_type_name_is_refused(engine):
    error = _error(
        engine, "SELECT * FROM json_to_recordset('[{\"n\":1}]') AS t(n nosuchtype)"
    )
    assert error.code == "42704"
    assert 'type "nosuchtype" does not exist' in str(error)


@pytest.mark.parametrize(
    "payload,type_name,code",
    [
        ("[{\"n\":true}]", "int", "22P02"),
        ("[{\"n\":1.5}]", "int", "22P02"),
        ("[{\"n\":\"x\"}]", "int", "22P02"),
        ("[{\"n\":70000}]", "smallint", "22003"),
        ("[{\"n\":[1]}]", "int", "22P02"),
        ("[{\"n\":1}]", "timestamp with time zone", "22P02"),
        ("[{\"n\":\"x\"}]", "boolean", "22P02"),
    ],
)
def test_a_value_that_does_not_convert_is_refused(engine, payload, type_name, code):
    error = _error(
        engine,
        f"SELECT * FROM json_to_recordset('{payload}') AS t(n {type_name})",
    )
    assert error.code == code


def test_the_wrong_json_shape_is_refused(engine):
    assert (
        _error(engine, "SELECT * FROM json_to_record('[]') AS t(n int)").code
        == "22023"
    )
    assert (
        _error(engine, "SELECT * FROM json_to_recordset('{}') AS t(n int)").code
        == "22023"
    )
    assert (
        _error(engine, "SELECT * FROM json_to_recordset('[1]') AS t(n int)").code
        == "22023"
    )
    assert (
        _error(engine, "SELECT * FROM json_to_recordset('not json') AS t(n int)").code
        == "22P02"
    )


def test_the_time_zone_spellings_parse(engine):
    sql = (
        "SELECT * FROM json_to_recordset('[{\"a\":\"2020-01-02\",\"b\":\"ab\"}]') "
        "AS t(a timestamp with time zone, b character varying(3))"
    )
    assert _rows(engine, sql) == [("2020-01-02", "ab")]


def test_json_object_reads_one_alternating_array(engine):
    assert _rows(engine, "SELECT json_object(ARRAY['a','1','b','2'])") == [
        ('{"a":"1","b":"2"}',)
    ]


def test_json_object_reads_two_parallel_arrays(engine):
    assert _rows(engine, "SELECT json_object(ARRAY['a','b'], ARRAY['1','2'])") == [
        ('{"a":"1","b":"2"}',)
    ]


def test_a_repeated_key_keeps_the_last_value(engine):
    assert _rows(engine, "SELECT json_object(ARRAY['a','1','a','2'])") == [
        ('{"a":"2"}',)
    ]


def test_a_null_value_is_json_null_and_a_null_key_is_refused(engine):
    assert _rows(engine, "SELECT json_object(ARRAY['a',NULL])") == [('{"a":null}',)]
    assert _error(engine, "SELECT json_object(ARRAY[NULL,'1'])").code == "22004"


def test_json_object_nests_as_json(engine):
    assert _rows(
        engine, "SELECT json_build_object('k', json_object(ARRAY['a','1']))"
    ) == [('{"k":{"a":"1"}}',)]


def test_json_object_refuses_the_wrong_arity(engine):
    odd = _error(engine, "SELECT json_object(ARRAY['a','1','b'])")
    assert odd.code == "22023"
    assert "even number of elements" in str(odd)
    lengths = _error(engine, "SELECT json_object(ARRAY['a','b'], ARRAY['1'])")
    assert lengths.code == "22023"
    assert "mismatched array lengths" in str(lengths)


def test_postgres_has_no_scalar_json_object(engine):
    assert _error(engine, "SELECT json_object('a','1')").code == "42883"
    assert _error(engine, "SELECT json_object()").code == "42883"


def test_a_null_array_is_a_null_result(engine):
    assert _rows(engine, "SELECT json_object(NULL)") == [(None,)]


def test_the_other_dialects_keep_their_variadic_form(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "other.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1.0, 0.0], {"n": 1})
    try:
        for dialect in ("mysql", "sqlite"):
            engine = Engine(
                db,
                Catalog.from_store(db, table="t", key="id", vector="v"),
                dialect=dialect,
            )
            assert _rows(engine, "SELECT json_object('a', 1)") == [({"a": 1},)]
            # The array forms are PostgreSQL only.
            assert (
                _error(engine, "SELECT json_object(ARRAY['a','1'])").code
                == "42883"
            )
            assert _error(
                engine, "SELECT jsonb_object(ARRAY['a','1'])"
            ).code == "42883"
    finally:
        db.close()


def test_the_record_functions_are_postgres_only(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "only.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1.0, 0.0], {"n": 1})
    try:
        for dialect in ("mysql", "sqlite"):
            engine = Engine(
                db,
                Catalog.from_store(db, table="t", key="id", vector="v"),
                dialect=dialect,
            )
            with pytest.raises(Exception):
                engine.execute(
                    "SELECT * FROM json_to_recordset('[{\"n\":1}]') AS t(n int)"
                )
    finally:
        db.close()
