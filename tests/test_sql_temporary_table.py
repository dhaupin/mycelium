"""CREATE TEMPORARY TABLE (T444-SQL-ZKH67).

A temporary table is a normal table for the life of the session that created
it: it is listed in the catalog, accepts reads and writes, and is dropped with
its rows when the session closes. It is never written to the schema file.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

def _open(tmp_path, dialect="sqlite"):
    path = tmp_path / "temp.npz"
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put_many(["a"], [[1.0, 0.0]], [{"n": 1}])
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect=dialect)
    return path, db, engine


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_a_temporary_table_accepts_reads_and_writes(tmp_path, dialect):
    path, db, engine = _open(tmp_path, dialect)
    try:
        engine.execute(
            "CREATE TEMPORARY TABLE scratch ("
            "id TEXT PRIMARY KEY, v VECTOR(2), n INTEGER)"
        )
        engine.execute("INSERT INTO scratch (id, v, n) VALUES ('x', '[1,0]', 5)")
        engine.execute("INSERT INTO scratch (id, v, n) VALUES ('y', '[0,1]', 6)")
        result = engine.execute("SELECT id, n FROM scratch ORDER BY id")
        assert result.rows == (("x", 5), ("y", 6))
        assert engine.execute("SELECT count(*) FROM scratch").rows == ((2,),)
    finally:
        db.close()


def test_temp_and_temporary_both_parse(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE one (id TEXT PRIMARY KEY, v VECTOR(2))")
        engine.execute("CREATE TEMPORARY TABLE two (id TEXT PRIMARY KEY, v VECTOR(2))")
        names = {table.name for table in engine.catalog.tables.values()}
        assert {"one", "two"} <= names
    finally:
        db.close()


def test_the_schema_file_does_not_record_a_temporary_table(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
    finally:
        db.close()
    assert "scratch" not in path.with_suffix(path.suffix + ".schema.json").read_text()


def test_closing_the_session_drops_the_table_and_its_rows(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        engine.execute("INSERT INTO scratch (id, v) VALUES ('x', '[1,0]')")
        assert len(db) == 2
        engine.close()
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM scratch")
        assert excinfo.value.code == "42P01"
        assert len(db) == 1
    finally:
        db.close()


def test_a_temporary_table_is_gone_after_a_reopen(tmp_path):
    path, db, engine = _open(tmp_path)
    engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
    engine.execute("INSERT INTO scratch (id, v) VALUES ('x', '[1,0]')")
    engine.close()
    db.close()
    reopened = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    try:
        assert len(reopened) == 1
    finally:
        reopened.close()


def test_drop_table_removes_a_temporary_table_early(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        engine.execute("INSERT INTO scratch (id, v) VALUES ('x', '[1,0]')")
        engine.execute("DROP TABLE scratch")
        assert len(db) == 1
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT id FROM scratch")
        assert excinfo.value.code == "42P01"
    finally:
        db.close()


def test_a_temporary_table_shows_up_in_the_catalog_surfaces(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        tables = engine.execute(
            "SELECT table_name FROM information_schema.tables ORDER BY table_name"
        )
        names = [row[0] for row in tables.rows]
        assert "scratch" in names
        master = engine.execute(
            "SELECT name, type FROM sqlite_master ORDER BY name"
        )
        assert ("scratch", "table") in master.rows
    finally:
        db.close()


def test_if_not_exists_keeps_the_first_definition(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        engine.execute(
            "CREATE TEMP TABLE IF NOT EXISTS scratch (id TEXT PRIMARY KEY, v VECTOR(2))"
        )
        assert len([t for t in engine.catalog.tables.values() if t.name == "scratch"]) == 1
    finally:
        db.close()


def test_a_second_table_with_the_same_name_is_rejected(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        with pytest.raises(SQLError) as excinfo:
            engine.execute("CREATE TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))")
        assert excinfo.value.code == "42P07"
    finally:
        db.close()


def test_creating_a_temporary_table_inside_a_transaction_fails_closed(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.execute("BEGIN")
        try:
            with pytest.raises(SQLError) as excinfo:
                engine.execute(
                    "CREATE TEMP TABLE scratch (id TEXT PRIMARY KEY, v VECTOR(2))"
                )
            assert excinfo.value.code == "0A000"
        finally:
            engine.execute("ROLLBACK")
    finally:
        db.close()


def test_close_is_idempotent_without_temporary_tables(tmp_path):
    path, db, engine = _open(tmp_path)
    try:
        engine.close()
        engine.close()
    finally:
        db.close()
