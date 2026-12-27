"""PostgreSQL scalar and array surface: POSITION, TO_DATE, AGE, arrays."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture()
def engine(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "pg.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put("a", [1, 0, 0], {"tenant": "t1", "n": 1})
    store.put("b", [0, 1, 0], {"tenant": "t2", "n": 2})
    try:
        yield Engine(store, Catalog.from_store(store), dialect="postgres")
    finally:
        store.close()


@pytest.fixture()
def array_engine(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "arrays.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put("a", [1, 0, 0], {"tags": ["x"], "scores": [10]})
    store.put("c", [0, 1, 0], {"tags": ["x", "y"], "scores": [7, 8, 9]})
    try:
        yield Engine(store, Catalog.from_store(store), dialect="postgres")
    finally:
        store.close()


def _one(engine, sql):
    return engine.execute(sql).rows[0][0]


def test_position_counts_from_one_and_zero_when_absent(engine):
    assert _one(engine, "SELECT POSITION('b' IN 'abc')") == 2
    assert _one(engine, "SELECT POSITION('abc' IN 'abc')") == 1
    assert _one(engine, "SELECT POSITION('z' IN 'abc')") == 0


def test_array_literal_and_length(engine):
    assert _one(engine, "SELECT ARRAY[1, 2, 3]") == [1, 2, 3]
    assert _one(engine, "SELECT ARRAY['a', 'b']") == ["a", "b"]
    assert _one(engine, "SELECT ARRAY[]") == []
    assert _one(engine, "SELECT ARRAY_LENGTH(ARRAY[1, 2, 3], 1)") == 3
    assert _one(engine, "SELECT ARRAY_LENGTH(ARRAY[1, 2, 3], 2)") is None


def test_string_to_array_and_array_to_json(engine):
    assert _one(engine, "SELECT STRING_TO_ARRAY('a,b,c', ',')") == ["a", "b", "c"]
    assert _one(engine, "SELECT STRING_TO_ARRAY('a,,c', ',', '')") == ["a", None, "c"]
    assert _one(engine, "SELECT ARRAY_TO_JSON(ARRAY[1, 2])") == [1, 2]
    assert _one(engine, "SELECT ARRAY_TO_JSON(NULL)") is None


def test_array_length_refuses_a_non_array(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT ARRAY_LENGTH('nope', 1)")
    assert error.value.code == "42804"


def test_to_date_round_trips_the_documented_patterns(engine):
    assert _one(engine, "SELECT TO_DATE('05/12/2026', 'DD/MM/YYYY')") == "2026-12-05"
    assert _one(engine, "SELECT TO_DATE('2026-12-05 07:08:09', 'YYYY-MM-DD HH24:MI:SS')") == (
        "2026-12-05"
    )
    assert _one(engine, "SELECT TO_DATE('05 Dec 2026', 'DD Mon YYYY')") == "2026-12-05"
    assert _one(engine, "SELECT TO_DATE('07:08 PM', 'HH12:MI AM')") == "1900-01-01"


def test_to_date_returns_null_for_unparseable_input(engine):
    assert _one(engine, "SELECT TO_DATE('garbage', 'YYYY-MM-DD')") is None
    assert _one(engine, "SELECT TO_DATE('2026-13-45', 'YYYY-MM-DD')") is None


def test_age_reports_calendar_units(engine):
    assert _one(engine, "SELECT AGE('2025-01-01', '2026-03-15')") == "1 year 2 mons 14 days"
    assert _one(engine, "SELECT AGE('2026-03-15', '2026-03-15')") == "00:00:00"
    assert _one(engine, "SELECT AGE('2026-03-15 10:00:00', '2026-03-15 12:30:00')") == (
        "02:30:00"
    )


def test_array_agg_collects_and_orders(engine):
    assert _one(engine, "SELECT ARRAY_AGG(id) FROM documents") == ["a", "b"]
    assert _one(engine, "SELECT ARRAY_AGG(id ORDER BY id DESC) FROM documents") == ["b", "a"]
    assert _one(engine, "SELECT ARRAY_AGG(DISTINCT tenant) FROM documents") == ["t1", "t2"]


def test_array_agg_keeps_nulls_as_postgres_does(engine):
    assert _one(engine, "SELECT ARRAY_AGG(NULL) FROM documents") == [None, None]
    assert _one(engine, "SELECT ARRAY_AGG(tenant) FROM documents WHERE id = 'a'") == ["t1"]


def test_the_mysql_grammar_forms_stay_out_of_postgres(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT JSON_SET('{\"a\": 1}', '$.a', 2)")
    assert error.value.code == "42883"


# --- array element access and ANY/ALL (T434) -------------------------------


def test_a_subscript_is_one_based_and_nulls_outside_the_bounds(engine):
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[1]") == 10
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[3]") == 30
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[4]") is None
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[0]") is None
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[-1]") is None
    assert _one(engine, "SELECT (NULL::text[])[1]") is None


def test_a_subscript_walks_nested_arrays_and_payload_values(array_engine):
    assert _one(array_engine, "SELECT (ARRAY[ARRAY[1, 2], ARRAY[3, 4]])[2][1]") == 3
    rows = array_engine.execute(
        "SELECT id, scores[2] FROM documents ORDER BY id"
    ).rows
    assert rows == (("a", None), ("c", 8))
    sliced = array_engine.execute(
        "SELECT scores[1:2] FROM documents WHERE id = 'c'"
    ).rows
    assert sliced == (([7, 8],),)


def test_a_slice_clamps_and_keeps_the_endpoints(engine):
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[1:2]") == [10, 20]
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[:2]") == [10, 20]
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[2:]") == [20, 30]
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[:]") == [10, 20, 30]
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[2:99]") == [20, 30]
    assert _one(engine, "SELECT (ARRAY[10, 20, 30])[3:1]") == []


def test_a_subscript_needs_an_array_and_an_integer(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT 'abc'[1]")
    assert error.value.code == "42804"
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT (ARRAY[1, 2])[1.5]")
    assert error.value.code == "42804"


def test_any_and_all_use_three_valued_logic(engine):
    assert _one(engine, "SELECT 3 = ANY(ARRAY[1, 2, 3])") is True
    assert _one(engine, "SELECT 4 = ANY(ARRAY[1, 2, 3])") is False
    assert _one(engine, "SELECT 3 = ANY(ARRAY[1, NULL])") is None
    assert _one(engine, "SELECT 3 = ALL(ARRAY[3, 3])") is True
    assert _one(engine, "SELECT 3 = ALL(ARRAY[3, 4])") is False
    assert _one(engine, "SELECT 3 = ALL(ARRAY[3, NULL])") is None
    assert _one(engine, "SELECT 2 < ANY(ARRAY[1, 3])") is True
    assert _one(engine, "SELECT 3 <> ALL(ARRAY[1, 2])") is True
    assert _one(engine, "SELECT 3 = SOME(ARRAY[3])") is True
    assert _one(engine, "SELECT NULL = ANY(ARRAY[1])") is None
    assert _one(engine, "SELECT 3 = ANY(NULL::int[])") is None
    assert _one(engine, "SELECT 3 = ANY(ARRAY[]::int[])") is False
    assert _one(engine, "SELECT 3 = ALL(ARRAY[]::int[])") is True


def test_any_reads_a_payload_array_in_a_where_clause(array_engine):
    rows = array_engine.execute(
        "SELECT id FROM documents WHERE 'y' = ANY(tags) ORDER BY id"
    ).rows
    assert rows == (("c",),)
    rows = array_engine.execute(
        "SELECT id FROM documents WHERE NOT 'z' = ANY(tags) ORDER BY id"
    ).rows
    assert rows == (("a",), ("c",))
    rows = array_engine.execute(
        "SELECT id FROM documents WHERE 8 = ANY(scores) ORDER BY id"
    ).rows
    assert rows == (("c",),)


def test_any_and_all_need_an_array_on_the_right(engine):
    for sql in ("SELECT 3 = ANY(5)", "SELECT 3 = ALL('abc')"):
        with pytest.raises(SQLError) as error:
            _one(engine, sql)
        assert error.value.code == "42809"


def test_any_over_a_subquery_folds_the_quantifier(engine):
    assert _one(engine, "SELECT 1 = ANY(SELECT n FROM documents)") is True
    assert _one(engine, "SELECT 9 = ANY(SELECT n FROM documents)") is False
    assert _one(engine, "SELECT 1 = ALL(SELECT n FROM documents WHERE n <= 1)") is True
    assert _one(engine, "SELECT 1 = ALL(SELECT n FROM documents)") is False
    assert _one(engine, "SELECT 3 = ANY(SELECT n FROM documents WHERE n > 9)") is False
    assert _one(engine, "SELECT 3 = ALL(SELECT n FROM documents WHERE n > 9)") is True
    assert _one(engine, "SELECT 1 = SOME(SELECT n FROM documents)") is True


def test_any_over_a_subquery_keeps_three_valued_logic(engine):
    assert _one(engine, "SELECT 3 = ANY(SELECT NULL::int)") is None
    assert _one(engine, "SELECT 3 = ALL(SELECT NULL::int)") is None
    assert _one(engine, "SELECT NULL = ANY(SELECT n FROM documents)") is None
    # An empty set decides the fold before the scalar's NULL is considered.
    assert _one(engine, "SELECT NULL = ANY(SELECT n FROM documents WHERE n > 9)") is False
    assert _one(engine, "SELECT NULL = ALL(SELECT n FROM documents WHERE n > 9)") is True
    assert _one(engine, "SELECT NULL = ANY(ARRAY[]::int[])") is False
    assert _one(engine, "SELECT NULL = ALL(ARRAY[]::int[])") is True


def test_any_over_a_subquery_is_correlated_and_composable(engine):
    rows = engine.execute(
        "SELECT id FROM documents WHERE n = ANY(SELECT n FROM documents "
        "WHERE tenant = documents.tenant AND n < 2) ORDER BY id"
    ).rows
    assert rows == (("a",),)
    rows = engine.execute(
        "SELECT id FROM documents WHERE tenant = 't1' "
        "AND n > ALL(SELECT n FROM documents WHERE tenant = 't1') ORDER BY id"
    ).rows
    assert rows == ()
    rows = engine.execute(
        "SELECT id, n = ANY(SELECT n FROM documents WHERE tenant = documents.tenant) "
        "FROM documents ORDER BY id"
    ).rows
    assert rows == (("a", True), ("b", True))


def test_any_over_a_subquery_requires_one_column(engine):
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT 1 = ANY(SELECT id, n FROM documents)")
    assert error.value.code == "42601"
    with pytest.raises(SQLError) as in_error:
        engine.execute("SELECT 1 IN (SELECT id, n FROM documents)")
    assert in_error.value.code == "42601"


def test_array_concat_takes_an_array_on_either_side(engine):
    assert _one(engine, "SELECT ARRAY[1, 2] || ARRAY[3]") == [1, 2, 3]
    assert _one(engine, "SELECT ARRAY[1, 2] || 3") == [1, 2, 3]
    assert _one(engine, "SELECT 3 || ARRAY[1, 2]") == [3, 1, 2]
    assert _one(engine, "SELECT 'a' || 'b'") == "ab"
