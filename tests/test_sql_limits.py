"""Bounded work and output limits for hostile SQL input."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse


@pytest.fixture
def engine(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "limits.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        yield Engine(db, Catalog.from_store(db), dialect="postgres")
    finally:
        db.close()


def test_sql_statement_size_is_bounded():
    with pytest.raises(SQLSyntaxError, match="too large"):
        parse("SELECT " + "1" * 4_000_000)


def test_string_output_is_bounded(engine):
    with pytest.raises(SQLError, match="too large"):
        engine.execute("SELECT format('%2000000d', 1)")
    with pytest.raises(SQLError, match="too large"):
        engine.execute("SELECT repeat('x', 2000000)")


def test_zeroblob_is_bounded(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "limits-sqlite.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        with pytest.raises(SQLError, match="too large"):
            engine.execute("SELECT zeroblob(2000000)")
    finally:
        db.close()


def test_regex_input_is_bounded(engine):
    pattern = "a" * 4_097
    with pytest.raises(SQLError, match="pattern is too large"):
        engine.execute(
            "SELECT regexp_replace('abc', '" + pattern + "', 'x')"
        )


def test_json_path_components_are_bounded(engine):
    path = "{" + ",".join(["a"] * 257) + "}"
    with pytest.raises(SQLError, match="too many components"):
        engine.execute("SELECT '{\"a\": 1}' #> '" + path + "'")


def test_json_containment_depth_is_bounded(engine):
    value = "1"
    for _ in range(102):
        value = '{"a":' + value + "}"
    with pytest.raises(SQLError, match="deeply nested"):
        engine.execute("SELECT '" + value + "' @> '" + value + "'")
