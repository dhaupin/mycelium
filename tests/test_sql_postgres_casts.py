"""PostgreSQL typed literals, `::` casts, and temporal subtraction."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engine(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "casts.npz",
        dim=3,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put("a", [1, 0, 0], {"tenant": "t1"})
    try:
        yield Engine(store, Catalog.from_store(store), dialect="postgres")
    finally:
        store.close()


def _one(engine, sql):
    return engine.execute(sql).rows[0][0]


def test_typed_literals(engine):
    assert _one(engine, "SELECT DATE '2026-01-31'") == "2026-01-31"
    assert _one(engine, "SELECT TIMESTAMP '2026-01-31 10:11:12'") == "2026-01-31 10:11:12"


def test_the_double_colon_cast_matches_the_literal(engine):
    assert _one(engine, "SELECT '2026-01-31'::date") == "2026-01-31"
    assert _one(engine, "SELECT '2026-01-31 10:11:12'::timestamp") == "2026-01-31 10:11:12"
    assert _one(engine, "SELECT '2026-01-01'::date = DATE '2026-01-01'") is True


def test_scalar_casts(engine):
    assert _one(engine, "SELECT '42'::int") == 42
    assert _one(engine, "SELECT 'true'::boolean") is True
    assert _one(engine, "SELECT 'f'::bool") is False
    assert _one(engine, "SELECT '{\"a\": 1}'::jsonb") == {"a": 1}


def test_array_casts_from_a_literal_and_from_array(engine):
    assert _one(engine, "SELECT '{1,2,3}'::int[]") == [1, 2, 3]
    assert _one(engine, "SELECT '{a,b}'::text[]") == ["a", "b"]
    assert _one(engine, "SELECT ARRAY[1,2]::text[]") == ["1", "2"]
    assert _one(engine, "SELECT ARRAY_LENGTH('{1,2,3}'::int[], 1)") == 3


def test_a_temporal_subtraction_is_an_interval(engine):
    assert _one(engine, "SELECT DATE '2026-03-15' - DATE '2026-01-01'") == "2 mons 14 days"
    assert _one(engine, "SELECT DATE '2026-01-01' - DATE '2026-03-15'") == "-2 mons 14 days"
    assert _one(
        engine, "SELECT TIMESTAMP '2026-03-15 12:30:00' - TIMESTAMP '2026-03-15 10:00:00'"
    ) == "02:30:00"


def test_a_temporal_still_takes_an_interval(engine):
    assert _one(engine, "SELECT DATE '2026-01-31' + INTERVAL '1 mon'") == "2026-02-28"
    assert _one(engine, "SELECT DATE '2026-01-31' - INTERVAL '1 mon'") == "2025-12-31"


def test_bad_casts_fail_closed(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT 'nope'::date")
    assert error.value.code == "22007"
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT '2026-13-45'::timestamp")
    assert error.value.code == "22007"
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT 'notjson'::jsonb")
    assert error.value.code == "22P02"
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT '{1,2'::int[]")
    assert error.value.code == "22P02"


def test_array_arithmetic_is_refused(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT '{1,2}'::int[] + '{3}'::int[]")
    assert error.value.code == "42883"


def test_adding_two_temporals_is_refused(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT DATE '2026-01-01' + DATE '2026-01-02'")
    assert error.value.code == "42883"


def test_mysql_has_no_typed_literal(engine):
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    with pytest.raises(SQLSyntaxError):
        mysql.execute("SELECT DATE '2026-01-01'")
    with pytest.raises(SQLSyntaxError):
        mysql.execute("SELECT '2026-01-01'::date")
