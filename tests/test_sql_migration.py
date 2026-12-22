"""Shared schema-migration coverage for PostgreSQL, MySQL, and SQLite."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


def _open(path):
    return MyceliumDB.open(
        path,
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _engine(db, dialect):
    return Engine(db, Catalog.from_store(db), dialect=dialect)


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
def test_rename_table_and_column_across_dialects(tmp_path, dialect):
    path = tmp_path / f"{dialect}.npz"
    db = _open(path)
    engine = _engine(db, dialect)
    try:
        engine.execute(
            "CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT, note TEXT, "
            "embedding BLOB)"
        )
        engine.execute(
            "INSERT INTO t (id, name, note, embedding) "
            "VALUES ('a', 'alpha', 'first', '[1, 0]')"
        )
        engine.execute("ALTER TABLE t RENAME COLUMN name TO title")
        engine.execute("ALTER TABLE t RENAME TO renamed")
        assert engine.execute("SELECT id, title, note FROM renamed").rows == (
            ("a", "alpha", "first"),
        )
    finally:
        db.close()

    db = _open(path)
    engine = _engine(db, dialect)
    try:
        assert engine.execute("SELECT id, title FROM renamed").rows == (
            ("a", "alpha"),
        )
        assert "renamed" in engine.catalog.tables
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
def test_drop_index_across_dialects(tmp_path, dialect):
    path = tmp_path / f"{dialect}.npz"
    db = _open(path)
    engine = _engine(db, dialect)
    try:
        engine.execute("CREATE TABLE t (id TEXT PRIMARY KEY, note TEXT)")
        engine.execute("CREATE INDEX t_note ON t (note)")
        assert [index.name for index in engine.catalog.table("t").indexes] == [
            "t_note"
        ]
        assert engine.execute("DROP INDEX t_note").tag == "DROP INDEX"
        assert engine.catalog.table("t").indexes == []
        with pytest.raises(SQLError, match="index does not exist"):
            engine.execute("DROP INDEX t_note")
        assert engine.execute("DROP INDEX IF EXISTS t_note").tag == "DROP INDEX"
        with pytest.raises(SQLError, match="primary-key index"):
            engine.execute("DROP INDEX t_pkey")
    finally:
        db.close()

    db = _open(path)
    engine = _engine(db, dialect)
    try:
        assert engine.catalog.table("t").indexes == []
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
def test_drop_column_migrates_payload_across_dialects(tmp_path, dialect):
    path = tmp_path / f"{dialect}.npz"
    db = _open(path)
    engine = _engine(db, dialect)
    try:
        engine.execute(
            "CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT, note TEXT, "
            "embedding BLOB)"
        )
        engine.execute(
            "INSERT INTO t (id, name, note, embedding) "
            "VALUES ('a', 'alpha', 'first', '[1, 0]')"
        )
        assert engine.execute("ALTER TABLE t DROP COLUMN note").tag == "ALTER TABLE"
        assert engine.execute("SELECT id, name FROM t").rows == (("a", "alpha"),)
        assert engine.execute(
            "ALTER TABLE t DROP COLUMN IF EXISTS note"
        ).tag == "ALTER TABLE"
        assert tuple(
            column.name for column in engine.execute("SELECT * FROM t").columns
        ) == ("id", "name", "embedding")
    finally:
        db.close()

    db = _open(path)
    engine = _engine(db, dialect)
    try:
        assert engine.execute("SELECT id, name FROM t").rows == (("a", "alpha"),)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ["postgres", "mysql", "sqlite"])
def test_drop_column_rejects_key_vector_and_indexed_columns(tmp_path, dialect):
    db = _open(tmp_path / f"{dialect}.npz")
    engine = _engine(db, dialect)
    try:
        engine.execute(
            "CREATE TABLE t (id TEXT PRIMARY KEY, note TEXT, embedding BLOB)"
        )
        with pytest.raises(SQLError, match="primary-key column"):
            engine.execute("ALTER TABLE t DROP COLUMN id")
        with pytest.raises(SQLError, match="vector column"):
            engine.execute("ALTER TABLE t DROP COLUMN embedding")
        engine.execute("CREATE INDEX t_note ON t (note)")
        with pytest.raises(SQLError, match="index t_note depends"):
            engine.execute("ALTER TABLE t DROP COLUMN note")
    finally:
        db.close()


def test_drop_column_rejects_view_trigger_and_foreign_key_dependencies(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    engine = _engine(db, "sqlite")
    try:
        engine.execute("CREATE TABLE parent (id TEXT PRIMARY KEY, note TEXT)")
        engine.execute(
            "CREATE TABLE child (id TEXT PRIMARY KEY, parent_note TEXT, "
            "FOREIGN KEY (parent_note) REFERENCES parent(id))"
        )
        with pytest.raises(SQLError, match="foreign key depends"):
            engine.execute("ALTER TABLE child DROP COLUMN parent_note")
        engine.execute("CREATE VIEW v AS SELECT id, note FROM parent")
        with pytest.raises(SQLError, match="view v depends"):
            engine.execute("ALTER TABLE parent DROP COLUMN note")
        engine.execute("DROP VIEW v")
        engine.execute(
            "CREATE TRIGGER tr AFTER UPDATE ON parent WHEN NEW.note IS NOT NULL "
            "BEGIN SELECT 1; END"
        )
        with pytest.raises(SQLError, match="trigger tr depends"):
            engine.execute("ALTER TABLE parent DROP COLUMN note")
    finally:
        db.close()


def test_insert_plan_memo_follows_schema_changes(tmp_path):
    """A repeated INSERT text must not reuse a plan from before the ALTER."""
    db = _open(tmp_path / "memo.myc")
    try:
        engine = _engine(db, "sqlite")
        engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, note TEXT)")
        engine.execute("INSERT INTO t VALUES (1, 'a')")
        engine.execute("ALTER TABLE t ADD COLUMN extra INTEGER")
        engine.execute("INSERT INTO t VALUES (2, 'b', 7)")
        engine.execute("ALTER TABLE t RENAME COLUMN note TO label")
        engine.execute("INSERT INTO t VALUES (3, 'c', 8)")
        rows = [tuple(row) for row in engine.execute("SELECT * FROM t ORDER BY id").rows]
        assert rows == [(1, "a", None), (2, "b", 7), (3, "c", 8)]
    finally:
        db.close()
