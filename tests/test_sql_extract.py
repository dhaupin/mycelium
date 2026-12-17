"""EXTRACT and DATE_PART compatibility."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture(params=("postgres", "mysql"))
def engine(request, tmp_path):
    db = MyceliumDB.open(
        tmp_path / f"extract-{request.param}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        yield Engine(db, Catalog.from_store(db), dialect=request.param)
    finally:
        db.close()


def _extract(engine, field, value="'2024-03-05 06:07:08.500000'"):
    return engine.execute(f"SELECT EXTRACT({field} FROM {value})").rows[0][0]


def test_extract_calendar_fields(engine):
    assert _extract(engine, "YEAR") == 2024
    assert _extract(engine, "MONTH") == 3
    assert _extract(engine, "DAY") == 5
    assert _extract(engine, "HOUR") == 6
    assert _extract(engine, "MINUTE") == 7
    assert _extract(engine, "SECOND") == 8.5
    assert _extract(engine, "MILLISECONDS") == 8500.0
    assert _extract(engine, "MICROSECONDS") == 8_500_000


def test_extract_week_and_epoch_fields(engine):
    assert _extract(engine, "DOW") == 2
    assert _extract(engine, "ISODOW") == 2
    assert _extract(engine, "DOY") == 65
    assert _extract(engine, "WEEK") == 10
    assert _extract(engine, "QUARTER") == 1
    assert _extract(engine, "EPOCH", "'1970-01-01 00:00:01'") == 1.0
    assert _extract(engine, "YEAR_MONTH") == 202403
    assert _extract(engine, "HOUR_MINUTE") == 607


def test_date_part_is_postgres_only(engine):
    if engine.dialect.name == "mysql":
        with pytest.raises(SQLError, match="date_part"):
            engine.execute(
                "SELECT DATE_PART('year', '2024-03-05 06:07:08')"
            )
        return
    assert engine.execute(
        "SELECT DATE_PART('year', '2024-03-05 06:07:08')"
    ).rows == ((2024,),)


def test_extract_rejects_unknown_fields(engine):
    with pytest.raises(SQLError, match="EXTRACT field"):
        _extract(engine, "FORTNIGHT")


def test_extract_is_rejected_by_sqlite(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "extract-sqlite.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        with pytest.raises(SQLError, match="extract"):
            engine.execute(
                "SELECT EXTRACT(YEAR FROM '2024-03-05 06:07:08')"
            )
    finally:
        db.close()
