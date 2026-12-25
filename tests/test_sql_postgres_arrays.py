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
    store.put("a", [1, 0, 0], {"tenant": "t1"})
    store.put("b", [0, 1, 0], {"tenant": "t2"})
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
