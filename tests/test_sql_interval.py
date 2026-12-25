"""MySQL `INTERVAL` arithmetic: `DATE_ADD(d, INTERVAL n unit)` and friends."""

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
        yield Engine(store, Catalog.from_store(store), dialect="mysql")
    finally:
        store.close()


def _one(engine, sql):
    return engine.execute(sql).rows[0][0]


def test_date_add_covers_every_supported_unit(engine):
    assert _one(engine, "SELECT DATE_ADD('2026-12-05 07:08:09', INTERVAL 1 SECOND)") == (
        "2026-12-05 07:08:10"
    )
    assert _one(engine, "SELECT DATE_ADD('2026-12-05 07:08:09', INTERVAL 1 MINUTE)") == (
        "2026-12-05 07:09:09"
    )
    assert _one(engine, "SELECT DATE_ADD('2026-12-05 07:08:09', INTERVAL 90 MINUTE)") == (
        "2026-12-05 08:38:09"
    )
    assert _one(engine, "SELECT DATE_ADD('2026-12-05', INTERVAL 1 WEEK)") == "2026-12-12"
    assert _one(engine, "SELECT DATE_ADD('2026-12-05', INTERVAL 1 MONTH)") == "2027-01-05"
    assert _one(engine, "SELECT DATE_ADD('2026-12-05', INTERVAL 1 QUARTER)") == "2027-03-05"
    assert _one(engine, "SELECT DATE_ADD('2026-12-05', INTERVAL 1 YEAR)") == "2027-12-05"


def test_month_arithmetic_clamps_to_the_end_of_the_month(engine):
    assert _one(engine, "SELECT DATE_ADD('2026-01-31', INTERVAL 1 MONTH)") == "2026-02-28"
    assert _one(engine, "SELECT DATE_ADD('2024-01-31', INTERVAL 1 MONTH)") == "2024-02-29"
    assert _one(engine, "SELECT DATE_SUB('2024-03-31', INTERVAL 1 MONTH)") == "2024-02-29"
    assert _one(engine, "SELECT DATE_ADD('2024-02-29', INTERVAL 1 YEAR)") == "2025-02-28"


def test_a_date_argument_stays_a_date(engine):
    # MySQL returns a date when the input carried no time.
    assert _one(engine, "SELECT DATE_ADD('2026-01-01', INTERVAL 1 DAY)") == "2026-01-02"
    assert _one(engine, "SELECT DATE_ADD('2026-01-01 00:00:00', INTERVAL 1 DAY)") == (
        "2026-01-02 00:00:00"
    )


def test_date_sub_and_the_two_argument_aliases(engine):
    assert _one(engine, "SELECT DATE_SUB('2026-03-01', INTERVAL 1 DAY)") == "2026-02-28"
    assert _one(engine, "SELECT ADDDATE('2026-01-01', 7)") == "2026-01-08"
    assert _one(engine, "SELECT SUBDATE('2026-01-08', 7)") == "2026-01-01"
    assert _one(engine, "SELECT ADDDATE('2026-01-01', INTERVAL 2 WEEK)") == "2026-01-15"


def test_null_propagates(engine):
    assert _one(engine, "SELECT DATE_ADD(NULL, INTERVAL 1 DAY)") is None
    assert _one(engine, "SELECT DATE_ADD('2026-01-01', INTERVAL NULL DAY)") is None


def test_an_unknown_unit_is_a_sql_error(engine):
    with pytest.raises(SQLError) as error:
        _one(engine, "SELECT DATE_ADD('2026-01-01', INTERVAL 1 FORTNIGHT)")
    assert error.value.code == "42000"


def test_interval_outside_date_arithmetic_is_a_syntax_error(engine):
    with pytest.raises(SQLSyntaxError) as error:
        engine.execute("SELECT INTERVAL 1 DAY")
    assert "DATE_ADD" in str(error.value)


def test_interval_is_mysql_only(engine):
    postgres = Engine(engine.db, engine.catalog, dialect="postgres")
    with pytest.raises(SQLError) as error:
        postgres.execute("SELECT DATE_ADD('2026-01-01', INTERVAL 1 DAY)")
    assert error.value.code == "42883"
