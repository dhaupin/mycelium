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


# --- target-list set-returning functions (SL9d) ----------------------------


def test_target_list_generate_series(engine):
    result = engine.execute("SELECT generate_series(1, 3)")
    assert result.rows == ((1,), (2,), (3,))
    assert [column.name for column in result.columns] == ["generate_series"]
    assert result.tag == "SELECT 3"
    assert engine.execute("SELECT generate_series(1, 3) AS n").rows == (
        (1,),
        (2,),
        (3,),
    )
    assert engine.execute("SELECT generate_series(0, 6, 3) AS n").rows == (
        (0,),
        (3,),
        (6,),
    )


def test_target_list_srf_expands_per_row(engine):
    assert engine.execute(
        "SELECT id, generate_series(1, 2) AS n FROM authors ORDER BY id"
    ).rows == (
        ("a1", 1),
        ("a1", 2),
        ("a2", 1),
        ("a2", 2),
        ("a3", 1),
        ("a3", 2),
    )


def test_two_target_list_srfs_expand_in_lockstep(engine):
    assert engine.execute(
        "SELECT generate_series(1, 2), generate_series(1, 3)"
    ).rows == ((1, 1), (2, 2), (None, 3))


def test_an_empty_srf_pads_with_null(engine):
    # ROWS FROM semantics: the longest result wins and the shorter pads.
    assert engine.execute(
        "SELECT generate_series(1, 2), generate_series(1, 0)"
    ).rows == ((1, None), (2, None))
    assert engine.execute("SELECT generate_series(1, 0)").rows == ()


def test_an_empty_srf_removes_every_row(engine):
    assert engine.execute(
        "SELECT id, generate_series(1, 0) AS n FROM authors"
    ).rows == ()
    assert engine.execute(
        "SELECT id, unnest(tags) AS tag FROM authors ORDER BY id"
    ).rows == (
        ("a1", "x"),
        ("a1", "y"),
        ("a3", "z"),
    )


def test_other_target_list_srfs(engine):
    assert engine.execute("SELECT unnest(ARRAY[10, 20]) AS n").rows == ((10,), (20,))
    assert engine.execute("SELECT json_array_elements('[1, 2]') AS j").rows == (
        (1,),
        (2,),
    )
    assert engine.execute(
        "SELECT regexp_split_to_table('a,b', ',') AS part"
    ).rows == (("a",), ("b",))
    assert engine.execute(
        "SELECT json_object_keys('{\"a\": 1}') AS k"
    ).rows == (("a",),)


def test_srf_limit_and_offset_count_expanded_rows(engine):
    assert engine.execute("SELECT generate_series(1, 1000) LIMIT 3").rows == (
        (1,),
        (2,),
        (3,),
    )
    assert engine.execute("SELECT generate_series(1, 5) OFFSET 3").rows == ((4,), (5,))
    assert engine.execute(
        "SELECT generate_series(1, 5) LIMIT 2 OFFSET 2"
    ).rows == ((3,), (4,))
    assert engine.execute(
        "SELECT id, generate_series(1, 3) AS n FROM authors LIMIT 4"
    ).rows == (("a1", 1), ("a1", 2), ("a1", 3), ("a2", 1))


def test_srf_distinct_and_star(engine):
    assert engine.execute(
        "SELECT DISTINCT generate_series(1, 2) AS n"
    ).rows == ((1,), (2,))
    assert engine.execute(
        "SELECT DISTINCT id FROM authors ORDER BY id"
    ).rows == (("a1",), ("a2",), ("a3",))
    assert engine.execute(
        "SELECT *, generate_series(1, 2) AS n FROM authors WHERE id = 'a2'"
    ).rows == (("a2", "Grace", "[]", 1), ("a2", "Grace", "[]", 2))


def test_srf_after_windows_and_aggregates_across_statements(engine):
    assert engine.execute(
        "SELECT row_number() OVER (ORDER BY id) AS rn, generate_series(1, 2) AS n "
        "FROM authors WHERE id = 'a1'"
    ).rows == ((1, 1), (1, 2))
    # Ordering by an expanded alias is not supported: the sort runs on input
    # rows, before expansion.
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT generate_series(1, 2) AS n FROM authors ORDER BY n"
        )
    assert error.value.code == "0A000"


def test_srf_rejections(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT id FROM authors WHERE id = generate_series(1, 2)")
    assert error.value.code == "0A000"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT 1 ORDER BY generate_series(1, 2)")
    assert error.value.code == "0A000"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT abs(generate_series(1, 2))")
    assert error.value.code == "0A000"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT array_agg(generate_series(1, 2))")
    assert error.value.code == "42803"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT count(*), generate_series(1, 2) FROM authors")
    assert error.value.code == "0A000"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT json_each('{\"a\": 1}')")
    assert error.value.code == "0A000"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT DISTINCT ON (id) generate_series(1, 2) FROM authors")
    assert error.value.code == "0A000"


def test_srf_keeps_the_generator_cap(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT generate_series(1, 1000001)")
    assert error.value.code == "54000"


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_srf_is_postgres_only(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"srf-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    try:
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT generate_series(1, 2) AS n")
        assert error.value.code == "42883"
    finally:
        db.close()


# --- table functions in a subquery or CTE FROM (T428) ----------------------


def test_a_table_function_in_a_subquery_from(engine):
    assert engine.execute(
        "SELECT (SELECT count(*) FROM generate_series(1, 3)) AS n"
    ).rows == ((3,),)
    assert engine.execute(
        "SELECT * FROM (SELECT * FROM generate_series(1, 3)) AS s"
    ).rows == ((1,), (2,), (3,))
    assert engine.execute(
        "SELECT * FROM (SELECT * FROM generate_series(1, 2) "
        "WITH ORDINALITY AS g(n, i)) s"
    ).rows == ((1, 1), (2, 2))


def test_a_table_function_in_a_cte(engine):
    assert engine.execute(
        "WITH t AS (SELECT * FROM json_each('{\"a\": 1}')) "
        "SELECT key, value FROM t"
    ).rows == (("a", 1),)
    assert engine.execute(
        "WITH t AS (SELECT n FROM generate_series(1, 3) AS g(n)) "
        "SELECT sum(n) FROM t"
    ).rows == ((6,),)


def test_subquery_table_function_columns_and_aliases(engine):
    result = engine.execute("SELECT * FROM (SELECT * FROM unnest(ARRAY[10, 20])) s")
    assert [column.name for column in result.columns] == ["unnest"]
    assert result.rows == ((10,), (20,))
    renamed = engine.execute(
        "SELECT * FROM (SELECT * FROM unnest(ARRAY[1, 2])) AS s(x)"
    )
    assert [column.name for column in renamed.columns] == ["x"]
    assert renamed.rows == ((1,), (2,))
    both = engine.execute(
        "SELECT * FROM (SELECT * FROM json_each_text('{\"a\": 1}')) s"
    )
    assert [column.name for column in both.columns] == ["key", "value"]
    assert both.rows == (("a", "1"),)
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT * FROM (SELECT * FROM json_each('{\"a\": 1}') AS g(one)) s"
        )
    assert error.value.code == "42601"
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT (SELECT count(*) FROM missing_function(1))")
    assert error.value.code == "42883"


def test_subquery_table_function_reads_no_outer_row(engine):
    assert engine.execute(
        "SELECT id, (SELECT count(*) FROM generate_series(1, 2)) AS n "
        "FROM authors WHERE id = 'a2'"
    ).rows == (("a2", 2),)
    # A LATERAL subquery may still read the left row.
    assert engine.execute(
        "SELECT d.id, s.n FROM authors d, "
        "LATERAL (SELECT * FROM generate_series(1, 2) AS g(n)) s "
        "WHERE d.id = 'a3'"
    ).rows == (("a3", 1), ("a3", 2))


# --- a derived table may name its columns (T428) ---------------------------


def test_a_derived_table_names_its_columns(engine):
    result = engine.execute("SELECT * FROM (SELECT 1, 2) s(a, b)")
    assert [column.name for column in result.columns] == ["a", "b"]
    assert result.rows == ((1, 2),)
    assert engine.execute(
        "SELECT a FROM (SELECT 1 AS x, 2 AS y) s(a, b) WHERE b = 2"
    ).rows == ((1,),)
    assert engine.execute("SELECT s.a FROM (SELECT 1) s(a)").rows == ((1,),)
    assert engine.execute(
        "SELECT sum(n) FROM (SELECT * FROM generate_series(1, 3)) g(n)"
    ).rows == ((6,),)
    assert engine.execute(
        "SELECT * FROM (SELECT * FROM json_each('{\"a\": 1}')) s(k, v)"
    ).rows == (("a", 1),)
    assert engine.execute(
        "SELECT * FROM (SELECT * FROM (SELECT 1) inner_s(x)) outer_s(y)"
    ).rows == ((1,),)


def test_a_derived_table_column_list_must_match(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM (SELECT 1, 2) s(a)")
    assert error.value.code == "42P10"
    assert "2 columns available but 1 columns specified" in str(error.value)
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM (SELECT 1) s(a, b)")
    assert error.value.code == "42P10"


def test_a_derived_table_column_list_keeps_select_distinct(engine):
    assert engine.execute(
        "SELECT DISTINCT a FROM (SELECT 1, 2) s(a, b)"
    ).rows == ((1,),)


# --- ROWS FROM (T430) ------------------------------------------------------


def test_rows_from_zips_functions_row_by_row(engine):
    assert engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(1, 2))"
    ).rows == ((1,), (2,))
    assert engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(1, 2), unnest(ARRAY[9, 8, 7]))"
    ).rows == ((1, 9), (2, 8), (None, 7))
    assert engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(1, 2) AS (a), "
        "generate_series(1, 3) AS (b))"
    ).rows == ((1, 1), (2, 2), (None, 3))
    assert engine.execute(
        "SELECT count(*) FROM ROWS FROM (generate_series(1, 5))"
    ).rows == ((5,),)
    assert engine.execute(
        "SELECT (SELECT count(*) FROM ROWS FROM (generate_series(1, 4)))"
    ).rows == ((4,),)


def test_rows_from_duplicate_names_need_an_alias_list(engine):
    # Two functions of one name produce two columns of one name. An alias
    # column list renames them, so the row can carry both.
    assert engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(1, 2), "
        "generate_series(3, 4)) AS r(a, b)"
    ).rows == ((1, 3), (2, 4))
    assert engine.execute(
        "SELECT * FROM ROWS FROM (json_each('{\"a\": 1}'), "
        "json_each('{\"b\": 2}')) AS r(k1, v1, k2, v2)"
    ).rows == (("a", 1, "b", 2),)
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT * FROM ROWS FROM (generate_series(1, 2), generate_series(3, 4))"
        )
    assert error.value.code == "42702"
    assert "AS (generate_series)" in str(error.value)


def test_rows_from_labels_ordinality_and_multi_column(engine):
    result = engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(1, 2)) WITH ORDINALITY AS t(n, i)"
    )
    assert [column.name for column in result.columns] == ["n", "i"]
    assert result.rows == ((1, 1), (2, 2))
    both = engine.execute(
        "SELECT * FROM ROWS FROM (json_each('{\"a\": 1}') AS (k1, v1), "
        "json_each('{\"b\": 2}') AS (k2, v2))"
    )
    assert [column.name for column in both.columns] == ["k1", "v1", "k2", "v2"]
    assert both.rows == (("a", 1, "b", 2),)
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM ROWS FROM (generate_series(1, 3)) AS t(a, b, c)")
    assert error.value.code == "42P10"


def test_rows_from_rejects_a_duplicate_function_name(engine):
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT * FROM ROWS FROM (generate_series(1, 2), generate_series(1, 3))"
        )
    assert error.value.code == "42702"
    assert "AS (generate_series)" in str(error.value)


@pytest.mark.parametrize("dialect", ["mysql", "sqlite"])
def test_rows_from_is_postgres_only(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / f"rows-from-{dialect}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    try:
        with pytest.raises((SQLError, SQLSyntaxError)) as error:
            engine.execute("SELECT * FROM ROWS FROM (generate_series(1, 2))")
        assert getattr(error.value, "code", "") == "42601"
    finally:
        db.close()


# --- generate_series over calendar values (T432) ---------------------------


def test_generate_series_walks_timestamps(engine):
    result = engine.execute(
        "SELECT generate_series(timestamp '2024-01-01', "
        "timestamp '2024-01-05', interval '1 day')"
    )
    assert [row[0] for row in result.rows] == [
        "2024-01-01 00:00:00",
        "2024-01-02 00:00:00",
        "2024-01-03 00:00:00",
        "2024-01-04 00:00:00",
        "2024-01-05 00:00:00",
    ]
    hours = engine.execute(
        "SELECT generate_series(timestamp '2024-01-01 00:00', "
        "timestamp '2024-01-01 06:00', interval '2 hours')"
    )
    assert [row[0] for row in hours.rows] == [
        "2024-01-01 00:00:00",
        "2024-01-01 02:00:00",
        "2024-01-01 04:00:00",
        "2024-01-01 06:00:00",
    ]


def test_generate_series_months_clamp_like_postgres(engine):
    dates = engine.execute(
        "SELECT generate_series(date '2024-01-01', date '2024-03-01', interval '1 month')"
    )
    assert [row[0] for row in dates.rows] == [
        "2024-01-01 00:00:00",
        "2024-02-01 00:00:00",
        "2024-03-01 00:00:00",
    ]
    clamped = engine.execute(
        "SELECT generate_series(timestamp '2024-01-31', "
        "timestamp '2024-05-31', interval '1 month')"
    )
    assert [row[0] for row in clamped.rows] == [
        "2024-01-31 00:00:00",
        "2024-02-29 00:00:00",
        "2024-03-29 00:00:00",
        "2024-04-29 00:00:00",
        "2024-05-29 00:00:00",
    ]


def test_generate_series_descends_and_rejects_a_zero_step(engine):
    descending = engine.execute(
        "SELECT generate_series(timestamp '2024-01-05', "
        "timestamp '2024-01-01', interval '-1 day')"
    )
    assert [row[0] for row in descending.rows] == [
        "2024-01-05 00:00:00",
        "2024-01-04 00:00:00",
        "2024-01-03 00:00:00",
        "2024-01-02 00:00:00",
        "2024-01-01 00:00:00",
    ]
    assert engine.execute(
        "SELECT generate_series(timestamp '2024-03-10', "
        "timestamp '2024-03-07', interval '1 day')"
    ).rows == ()
    for literal in ("0 second", "1 day -24 hours"):
        with pytest.raises(SQLError) as error:
            engine.execute(
                "SELECT generate_series(timestamp '2024-01-01', "
                f"timestamp '2024-01-02', interval '{literal}')"
            )
        assert error.value.code == "22023"


def test_generate_series_needs_an_interval_step(engine):
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT generate_series(timestamp '2024-01-01', timestamp '2024-01-02')"
        )
    assert error.value.code == "42883"


def test_generate_series_reads_clock_expressions(engine):
    assert engine.execute(
        "SELECT count(*) FROM generate_series(now(), now() + interval '2 hours', "
        "interval '30 minutes')"
    ).rows == ((5,),)
    assert engine.execute(
        "SELECT generate_series(NULL, timestamp '2024-01-04', interval '1 day')"
    ).rows == ()


def test_generate_series_temporal_works_in_from_and_rows_from(engine):
    aliased = engine.execute(
        "SELECT slot FROM generate_series(timestamp '2024-01-01', "
        "timestamp '2024-01-03', interval '1 day') AS g(slot)"
    )
    assert aliased.rows == (
        ("2024-01-01 00:00:00",),
        ("2024-01-02 00:00:00",),
        ("2024-01-03 00:00:00",),
    )
    ordinal = engine.execute(
        "SELECT * FROM generate_series(timestamp '2024-01-01', "
        "timestamp '2024-01-02', interval '1 day') WITH ORDINALITY AS g(slot, n)"
    )
    assert ordinal.rows == (("2024-01-01 00:00:00", 1), ("2024-01-02 00:00:00", 2))
    assert engine.execute(
        "SELECT * FROM ROWS FROM (generate_series(timestamp '2024-01-01', "
        "timestamp '2024-01-02', interval '1 day') AS (d)) AS t"
    ).rows == (("2024-01-01 00:00:00",), ("2024-01-02 00:00:00",))
    assert engine.execute(
        "SELECT (SELECT count(*) FROM generate_series(date '2024-01-01', "
        "date '2024-01-31', interval '1 week'))"
    ).rows == ((5,),)
    assert engine.execute(
        "SELECT generate_series(timestamp '2024-01-01', "
        "timestamp '2024-01-04', interval '1 day') LIMIT 2"
    ).rows == (("2024-01-01 00:00:00",), ("2024-01-02 00:00:00",))


def test_generate_series_temporal_keeps_the_generator_cap(engine):
    with pytest.raises(SQLError) as error:
        engine.execute(
            "SELECT count(*) FROM generate_series(timestamp '2024-01-01', "
            "timestamp '2025-01-01', interval '1 second')"
        )
    assert error.value.code == "54000"


def test_interval_keeps_one_sign_for_days_and_time(engine):
    for literal, expected in (
        ("1 day -2 hours", "22:00:00"),
        ("1 day -24 hours", "00:00:00"),
        ("26 hours", "1 day 02:00:00"),
        ("-2 hours", "-02:00:00"),
        ("1-2", "1 year 2 mons"),
    ):
        result = engine.execute(f"SELECT interval '{literal}'")
        assert result.rows == ((expected,),), literal


def test_unnest_zips_several_arrays_and_pads_with_null(engine):
    rows = engine.execute(
        "SELECT * FROM unnest(ARRAY[1, 2], ARRAY['a', 'b', 'c']) AS t(n, s)"
    ).rows
    assert rows == ((1, "a"), (2, "b"), (None, "c"))
    single = engine.execute("SELECT * FROM unnest(ARRAY[1, 2]) AS t(n)").rows
    assert single == ((1,), (2,))
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM unnest()")
    assert error.value.code == "42883"


def test_unnest_zips_keep_ordinality_and_work_in_a_derived_table(engine):
    rows = engine.execute(
        "SELECT * FROM unnest(ARRAY[1, 2], ARRAY['a']) "
        "WITH ORDINALITY AS t(n, s, o)"
    ).rows
    assert rows == ((1, "a", 1), (2, None, 2))
    counted = engine.execute(
        "SELECT count(*) FROM (SELECT * FROM unnest(ARRAY[1, 2], ARRAY[3, 4]) "
        "AS t(a, b)) AS s"
    ).rows
    assert counted == ((2,),)


def test_unnest_with_several_arrays_is_rejected_in_rows_from(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM ROWS FROM (unnest(ARRAY[1], ARRAY[2])) AS t")
    assert error.value.code == "42702"
