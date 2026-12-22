"""``DEFAULT NOW()`` is an expression, and it is evaluated on every INSERT.

The consumer's schema (synmergia's ``kv`` and ``shard_snapshots`` tables) stamps
``updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()``. That default used to be
refused ("only literal DEFAULT values are supported"), which made the whole
migration unappliable. It is now one temporal default, evaluated per row.
"""

import json
from datetime import datetime

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql import executor as executor_module
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import TemporalDefault, parse

KV_DDL = (
    "CREATE TABLE IF NOT EXISTS kv ("
    "key VARCHAR(255) PRIMARY KEY, "
    "value TEXT NOT NULL, "
    "updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())"
)


def _engine(tmp_path, name="temporal.myc"):
    db = MyceliumDB.open(
        tmp_path / name, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    catalog = Catalog.from_store(db, table="kv", key="key", vector=None)
    return db, Engine(db, catalog, dialect="postgres")


def _rows(result):
    names = [column.name for column in result.columns]
    return [dict(zip(names, row)) for row in result.rows]


def test_consumer_kv_ddl_applies_and_stamps_each_insert(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(KV_DDL)
    upsert = (
        "INSERT INTO kv (key, value) VALUES ($1, $2) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
    )
    engine.execute(upsert, ["acct:1", '{"level":3}'])
    engine.execute(upsert, ["acct:1", '{"level":4}'])
    rows = _rows(engine.execute("SELECT key, value, updated_at FROM kv"))
    assert len(rows) == 1
    assert rows[0]["value"] == '{"level":4}'
    assert rows[0]["updated_at"]
    db.close()


def test_the_default_is_evaluated_per_row_not_once_at_create(tmp_path, monkeypatch):
    ticks = iter(datetime(2026, 12, 21, 0, 0, second) for second in range(60))
    monkeypatch.setattr(executor_module, "_now_utc", lambda: next(ticks))

    db, engine = _engine(tmp_path)
    engine.execute(KV_DDL)
    engine.execute("INSERT INTO kv (key, value) VALUES ($1, $2)", ["a", "1"])
    engine.execute("INSERT INTO kv (key, value) VALUES ($1, $2)", ["b", "2"])
    rows = {
        row["key"]: row
        for row in _rows(engine.execute("SELECT key, updated_at FROM kv"))
    }
    assert rows["a"]["updated_at"] == "2026-12-21 00:00:00"
    assert rows["b"]["updated_at"] == "2026-12-21 00:00:01"
    db.close()


def test_current_timestamp_and_current_date_are_temporal_defaults(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(
        "CREATE TABLE stamps (id TEXT PRIMARY KEY, "
        "at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP, day DATE DEFAULT CURRENT_DATE)"
    )
    engine.execute("INSERT INTO stamps (id) VALUES ($1)", ["one"])
    row = _rows(engine.execute("SELECT at, day FROM stamps"))[0]
    assert row["at"]
    assert row["day"]
    db.close()


def test_a_literal_default_is_unchanged(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(
        "CREATE TABLE notes (id TEXT PRIMARY KEY, "
        "body TEXT DEFAULT 'empty', n INTEGER DEFAULT 7)"
    )
    engine.execute("INSERT INTO notes (id) VALUES ($1)", ["n1"])
    row = _rows(engine.execute("SELECT body, n FROM notes"))[0]
    assert row["body"] == "empty"
    assert row["n"] == 7
    db.close()


def test_set_default_in_an_update_reaches_the_clock(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(KV_DDL)
    engine.execute(
        "INSERT INTO kv (key, value, updated_at) VALUES ($1, $2, $3)",
        ["a", "1", "2020-01-01 00:00:00"],
    )
    engine.execute("UPDATE kv SET updated_at = DEFAULT WHERE key = $1", ["a"])
    row = _rows(engine.execute("SELECT updated_at FROM kv"))[0]
    assert row["updated_at"] != "2020-01-01 00:00:00"
    db.close()


def test_a_non_temporal_expression_default_is_still_refused():
    with pytest.raises(Exception) as info:
        parse("CREATE TABLE t (a TEXT DEFAULT LOWER('A'))")
    assert "temporal defaults" in str(info.value)


def test_the_temporal_default_survives_a_reopen(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(KV_DDL)
    engine.execute("INSERT INTO kv (key, value) VALUES ($1, $2)", ["first", "1"])
    db.flush()
    db.close()

    db2, engine2 = _engine(tmp_path)
    engine2.execute("INSERT INTO kv (key, value) VALUES ($1, $2)", ["second", "2"])
    rows = {
        row["key"]: row
        for row in _rows(engine2.execute("SELECT key, updated_at FROM kv"))
    }
    assert rows["second"]["updated_at"]
    db2.close()


def test_the_catalog_records_the_default_as_its_name(tmp_path):
    db, engine = _engine(tmp_path)
    engine.execute(KV_DDL)
    db.flush()
    schema_path = tmp_path / "temporal.myc.schema.json"
    assert schema_path.is_file()
    schema = json.loads(schema_path.read_text())
    columns = {column["name"]: column for column in schema["tables"][0]["columns"]}
    assert columns["updated_at"]["default"] == {"temporal": "current_timestamp"}
    assert columns["updated_at"]["has_default"] is True
    db.close()


def test_the_parser_maps_every_spelling_onto_one_clock():
    for sql, expected in (
        ("CREATE TABLE t (a TIMESTAMPTZ DEFAULT NOW())", "current_timestamp"),
        (
            "CREATE TABLE t (a TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP)",
            "current_timestamp",
        ),
        ("CREATE TABLE t (a TIMESTAMPTZ DEFAULT LOCALTIMESTAMP)", "current_timestamp"),
        ("CREATE TABLE t (a DATE DEFAULT CURRENT_DATE)", "current_date"),
        ("CREATE TABLE t (a TIME DEFAULT CURRENT_TIME)", "current_time"),
    ):
        default = parse(sql).columns[0].default
        assert isinstance(default, TemporalDefault)
        assert default.name == expected
