"""PostgreSQL `INTERVAL` literals and temporal arithmetic."""

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture()
def engine(tmp_path):
    store = MyceliumDB.open(
        tmp_path / "interval.npz",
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


def test_interval_text_parses_the_documented_forms(engine):
    assert _one(engine, "SELECT INTERVAL '1 day'") == "1 day"
    assert _one(engine, "SELECT INTERVAL '2 hours 30 minutes'") == "02:30:00"
    assert _one(engine, "SELECT INTERVAL '1 year 2 mons'") == "1 year 2 mons"
    assert _one(engine, "SELECT INTERVAL '1-2'") == "1 year 2 mons"
    assert _one(engine, "SELECT INTERVAL '7 days 03:04:05'") == "7 days 03:04:05"
    assert _one(engine, "SELECT INTERVAL '-1 day'") == "-1 day"


def test_a_unit_qualifier_applies_to_a_bare_number(engine):
    assert _one(engine, "SELECT INTERVAL '2' DAY") == "2 days"
    assert _one(engine, "SELECT INTERVAL '3' MON") == "3 mons"


def test_a_bare_number_is_seconds(engine):
    assert _one(engine, "SELECT INTERVAL '0'") == "00:00:00"
    assert _one(engine, "SELECT INTERVAL '3'") == "00:00:03"
    assert _one(engine, "SELECT INTERVAL '90'") == "00:01:30"
    assert _one(engine, "SELECT INTERVAL '-3'") == "-00:00:03"
    assert _one(engine, "SELECT INTERVAL '1 day 3'") == "1 day 00:00:03"
    assert _one(engine, "SELECT INTERVAL '1 mon 2'") == "1 mon 00:00:02"


def test_fractional_units_convert_to_time(engine):
    assert _one(engine, "SELECT INTERVAL '1.5 hours'") == "01:30:00"
    assert _one(engine, "SELECT INTERVAL '1.25 days'") == "1 day 06:00:00"
    assert _one(engine, "SELECT INTERVAL '0.5 weeks'") == "3 days 12:00:00"


def test_timestamp_plus_and_minus_interval(engine):
    assert _one(engine, "SELECT '2026-03-15 10:00:00' + INTERVAL '2 hours'") == (
        "2026-03-15 12:00:00"
    )
    assert _one(engine, "SELECT '2026-03-15 10:00:00' - INTERVAL '2 hours'") == (
        "2026-03-15 08:00:00"
    )
    assert _one(engine, "SELECT INTERVAL '1 day' + '2026-01-01 00:00:00'") == (
        "2026-01-02 00:00:00"
    )


def test_month_steps_clamp_and_a_date_stays_a_date(engine):
    assert _one(engine, "SELECT '2026-01-31' + INTERVAL '1 mon'") == "2026-02-28"
    assert _one(engine, "SELECT '2024-01-31' + INTERVAL '1 mon'") == "2024-02-29"
    assert _one(engine, "SELECT '2024-02-29' + INTERVAL '1 year'") == "2025-02-28"
    # A time component keeps the timestamp rendering.
    assert _one(engine, "SELECT '2026-01-31' + INTERVAL '1 mon 12:00:00'") == (
        "2026-02-28 12:00:00"
    )


def test_interval_plus_interval(engine):
    assert _one(engine, "SELECT INTERVAL '1 day' + INTERVAL '2 hours'") == "1 day 02:00:00"
    assert _one(engine, "SELECT INTERVAL '1 year' - INTERVAL '1 mon'") == "11 mons"


def test_interval_scaling_is_refused(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT INTERVAL '1 day' * 2")
    assert error.value.code == "42883"


def test_a_bad_interval_text_is_an_input_error(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT INTERVAL 'bogus'")
    assert error.value.code == "22007"
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT INTERVAL '1 fortnight'")
    assert error.value.code == "22007"


def test_the_literal_needs_a_string(engine):
    with pytest.raises(SQLSyntaxError):
        engine.execute("SELECT INTERVAL 1 DAY")


def test_mysql_keeps_its_own_interval_grammar(engine):
    mysql = Engine(engine.db, engine.catalog, dialect="mysql")
    with pytest.raises(SQLSyntaxError):
        mysql.execute("SELECT INTERVAL '1 day'")
    assert mysql.execute("SELECT DATE_ADD('2026-01-31', INTERVAL 1 MONTH)").rows[0][0] == (
        "2026-02-28"
    )
