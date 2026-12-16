"""SQLite ALTER TABLE RENAME support."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import TABLE_SEPARATOR, Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


def open_engine(path):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    return db, Engine(db, Catalog.from_store(db), dialect="sqlite")


def storage_keys(db):
    return set(db.store.keys())


def test_rename_table_moves_rows_and_updates_dependents(tmp_path):
    path = tmp_path / "rename.npz"
    db, sql = open_engine(path)
    try:
        sql.execute(
            "CREATE TABLE parents ("
            "id TEXT PRIMARY KEY, name TEXT, embedding BLOB)"
        )
        sql.execute(
            "INSERT INTO parents VALUES ('p', 'old', '[1,0]'), "
            "('q', 'other', '[0,1]')"
        )
        sql.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES parents(id) "
            "ON DELETE CASCADE, note TEXT)"
        )
        sql.execute("INSERT INTO children VALUES ('c', 'p', 'child')")
        sql.execute("CREATE VIEW parent_names AS SELECT id, name FROM parents")
        sql.execute("CREATE INDEX parent_name ON parents(name)")
        sql.execute(
            "CREATE TRIGGER parent_audit AFTER INSERT ON parents "
            "BEGIN INSERT INTO children(id, parent, note) "
            "VALUES (NEW.id, NEW.id, 'auto'); END"
        )
        before = storage_keys(db)
        assert any(key.startswith(f"parents{TABLE_SEPARATOR}") for key in before)

        assert sql.execute("ALTER TABLE parents RENAME TO people").tag == (
            "ALTER TABLE"
        )
        assert "parents" not in sql.catalog.tables
        people = sql.catalog.tables["people"]
        assert people.prefix == f"people{TABLE_SEPARATOR}"
        after = storage_keys(db)
        assert not any(key.startswith(f"parents{TABLE_SEPARATOR}") for key in after)
        assert any(key.startswith(f"people{TABLE_SEPARATOR}") for key in after)
        assert len(after) == len(before)

        assert sql.execute("SELECT id, name FROM people ORDER BY id").rows == (
            ("p", "old"),
            ("q", "other"),
        )
        assert sql.execute("SELECT * FROM parent_names ORDER BY id").rows == (
            ("p", "old"),
            ("q", "other"),
        )
        assert sql.catalog.views["parent_names"].sql == (
            "CREATE VIEW parent_names AS SELECT id, name FROM people"
        )
        trigger = sql.catalog.triggers["parent_audit"]
        assert trigger.table == "people"
        assert "ON people" in trigger.sql
        assert sql.catalog.tables["children"].foreign_keys[0].parent == "people"
        index_sql = sql.execute(
            "SELECT sql FROM sqlite_master WHERE name = 'parent_name'"
        ).rows[0][0]
        assert "ON people" in index_sql

        sql.execute("INSERT INTO people VALUES ('r', 'new', '[1,1]')")
        assert sql.execute(
            "SELECT id, parent, note FROM children ORDER BY id"
        ).rows == (
            ("c", "p", "child"),
            ("r", "r", "auto"),
        )
    finally:
        sql.close_transaction()
        db.close()

    db, sql = open_engine(path)
    try:
        assert "people" in sql.catalog.tables
        assert sql.execute("SELECT id, name FROM people ORDER BY id").rows == (
            ("p", "old"),
            ("q", "other"),
            ("r", "new"),
        )
        assert sql.execute("SELECT * FROM parent_names ORDER BY id").rows == (
            ("p", "old"),
            ("q", "other"),
            ("r", "new"),
        )
    finally:
        sql.close_transaction()
        db.close()


def test_rename_column_migrates_payload_and_updates_dependents(tmp_path):
    path = tmp_path / "rename_column.npz"
    db, sql = open_engine(path)
    try:
        sql.execute(
            "CREATE TABLE people ("
            "id TEXT PRIMARY KEY, name TEXT, score INT, embedding BLOB)"
        )
        sql.execute("INSERT INTO people VALUES ('p', 'old', 1, '[1,0]')")
        sql.execute("CREATE VIEW names AS SELECT id, name FROM people")
        sql.execute(
            "CREATE TRIGGER name_audit AFTER UPDATE ON people "
            "WHEN NEW.name != OLD.name "
            "BEGIN UPDATE people SET score = 2 WHERE id = NEW.id; END"
        )
        assert sql.execute(
            "ALTER TABLE people RENAME COLUMN name TO title"
        ).tag == ("ALTER TABLE")
        assert [column.name for column in sql.catalog.tables["people"].columns] == [
            "id",
            "title",
            "score",
            "embedding",
        ]
        assert sql.execute("SELECT id, title, score FROM people").rows == (
            ("p", "old", 1),
        )
        payload = db.get(f"people{TABLE_SEPARATOR}p")[1]
        assert payload == {"title": "old", "score": 1}
        assert sql.catalog.views["names"].sql == (
            "CREATE VIEW names AS SELECT id, title FROM people"
        )
        trigger = sql.catalog.triggers["name_audit"]
        assert "NEW.title" in trigger.sql
        assert "OLD.title" in trigger.sql
        sql.execute("UPDATE people SET title = 'new' WHERE id = 'p'")
        assert sql.execute("SELECT title, score FROM people").rows == (("new", 2),)
    finally:
        sql.close_transaction()
        db.close()

    db, sql = open_engine(path)
    try:
        assert sql.execute("SELECT id, title FROM people").rows == (("p", "new"),)
        assert sql.execute("SELECT * FROM names").rows == (("p", "new"),)
    finally:
        sql.close_transaction()
        db.close()


def test_rename_composite_key_column_keeps_storage_keys(tmp_path):
    db, sql = open_engine(tmp_path / "composite.npz")
    try:
        sql.execute(
            "CREATE TABLE pairs ("
            "a TEXT, b TEXT, value TEXT, embedding BLOB, PRIMARY KEY (a, b))"
        )
        sql.execute(
            "CREATE TABLE refs ("
            "id TEXT PRIMARY KEY, a TEXT, b TEXT, "
            "FOREIGN KEY (a, b) REFERENCES pairs(a, b))"
        )
        sql.execute("CREATE INDEX pairs_b ON pairs(b)")
        sql.execute("INSERT INTO pairs VALUES ('x', 'y', 'v', '[1,0]')")
        before = storage_keys(db)
        sql.execute("ALTER TABLE pairs RENAME COLUMN b TO label")
        assert storage_keys(db) == before
        pairs = sql.catalog.tables["pairs"]
        assert pairs.key_columns == ("a", "label")
        assert pairs.key == "a"
        assert sql.execute("SELECT a, label, value FROM pairs").rows == (
            ("x", "y", "v"),
        )
        assert sql.catalog.tables["refs"].foreign_keys[0].parent_columns == (
            "a",
            "label",
        )
        assert pairs.indexes[0].columns == ("label",)
        sql.execute("INSERT INTO pairs VALUES ('x', 'z', 'w', '[0,1]')")
        assert sql.execute("SELECT label FROM pairs ORDER BY label").rows == (
            ("y",),
            ("z",),
        )
    finally:
        sql.close_transaction()
        db.close()


def test_rename_key_and_vector_columns(tmp_path):
    db, sql = open_engine(tmp_path / "roles.npz")
    try:
        sql.execute(
            "CREATE TABLE keys (id TEXT PRIMARY KEY, name TEXT, embedding BLOB)"
        )
        sql.execute("INSERT INTO keys VALUES ('a', 'alpha', '[1,0]')")
        sql.execute("ALTER TABLE keys RENAME COLUMN id TO key")
        keys = sql.catalog.tables["keys"]
        assert keys.key == "key"
        assert keys.key_columns == ("key",)
        assert sql.execute("SELECT key, name FROM keys").rows == (("a", "alpha"),)
        sql.execute("INSERT INTO keys VALUES ('b', 'beta', '[0,1]')")
        assert sql.execute("SELECT key FROM keys ORDER BY key").rows == (
            ("a",),
            ("b",),
        )

        sql.execute("ALTER TABLE keys RENAME COLUMN embedding TO vector")
        assert sql.catalog.tables["keys"].vector == "vector"
        assert np.allclose(db.get(f"keys{TABLE_SEPARATOR}a")[0], [1, 0])
    finally:
        sql.close_transaction()
        db.close()


def test_rename_column_does_not_rewrite_another_tables_parent_column(tmp_path):
    db, sql = open_engine(tmp_path / "foreign_column.npz")
    try:
        sql.execute("CREATE TABLE other (name TEXT PRIMARY KEY)")
        sql.execute(
            "CREATE TABLE child (id TEXT PRIMARY KEY, name TEXT, "
            "FOREIGN KEY (name) REFERENCES other(name))"
        )
        sql.execute("ALTER TABLE child RENAME COLUMN name TO title")
        foreign_key = sql.catalog.tables["child"].foreign_keys[0]
        assert foreign_key.columns == ("title",)
        assert foreign_key.parent_columns == ("name",)
    finally:
        sql.close_transaction()
        db.close()


def test_rename_primary_documents_table_moves_unprefixed_keys(tmp_path):
    path = tmp_path / "documents.npz"
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put("a", [1, 0], {"title": "alpha"})
    db.put("b", [0, 1], {"title": "beta"})
    sql = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        assert sql.catalog.tables["documents"].prefix == ""
        sql.execute("ALTER TABLE documents RENAME TO notes")
        assert "documents" not in sql.catalog.tables
        assert sql.catalog.tables["notes"].prefix == f"notes{TABLE_SEPARATOR}"
        assert storage_keys(db) == {
            f"notes{TABLE_SEPARATOR}a",
            f"notes{TABLE_SEPARATOR}b",
        }
        assert sql.execute("SELECT id, title FROM notes ORDER BY id").rows == (
            ("a", "alpha"),
            ("b", "beta"),
        )
        assert np.allclose(db.get(f"notes{TABLE_SEPARATOR}a")[0], [1, 0])
    finally:
        sql.close_transaction()
        db.close()


def test_legacy_table_rename_keeps_trigger_body_references(tmp_path):
    db, sql = open_engine(tmp_path / "legacy_rename.npz")
    try:
        sql.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
        sql.execute(
            "CREATE TABLE child (id TEXT PRIMARY KEY, "
            "parent TEXT REFERENCES t(id))"
        )
        sql.execute(
            "CREATE TRIGGER tr AFTER INSERT ON t "
            "BEGIN INSERT INTO child(id, parent) VALUES (NEW.id, NEW.id); END"
        )
        sql.execute("PRAGMA legacy_alter_table = ON")
        sql.execute("ALTER TABLE t RENAME TO t2")
        assert sql.catalog.tables["child"].foreign_keys[0].parent == "t2"
        trigger = sql.catalog.triggers["tr"]
        assert trigger.table == "t2"
        assert "ON t2" in trigger.sql
        assert "INSERT INTO child" in trigger.sql
    finally:
        sql.close_transaction()
        db.close()


def test_rename_attached_table_only_updates_matching_schema(tmp_path):
    extra = tmp_path / "attached.npz"
    extra_db = MyceliumDB.open(
        extra, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    extra_sql = Engine(extra_db, Catalog.from_store(extra_db), dialect="sqlite")
    try:
        extra_sql.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
        extra_sql.execute(
            "CREATE TABLE child (id TEXT PRIMARY KEY, "
            "parent TEXT REFERENCES t(id))"
        )
        extra_sql.execute("INSERT INTO t VALUES ('a', 'attached')")
    finally:
        extra_sql.close_transaction()
        extra_db.close()

    db, sql = open_engine(tmp_path / "main.npz")
    try:
        sql.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
        sql.execute(
            "CREATE TABLE child (id TEXT PRIMARY KEY, "
            "parent TEXT REFERENCES t(id))"
        )
        sql.execute(f"ATTACH DATABASE '{extra}' AS other")
        sql.execute("ALTER TABLE other.t RENAME TO t2")
        assert sql.catalog.tables["child"].foreign_keys[0].parent == "t"
        attached = sql.catalog.attached["other"].catalog
        assert "t2" in attached.tables
        assert attached.tables["child"].foreign_keys[0].parent == "t2"
        assert sql.execute("SELECT id, name FROM other.t2").rows == (
            ("a", "attached"),
        )
    finally:
        sql.close_transaction()
        db.close()


def test_rename_errors_and_transaction_guard(tmp_path):
    db, sql = open_engine(tmp_path / "rename_errors.npz")
    try:
        sql.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
        sql.execute("CREATE TABLE other (id TEXT PRIMARY KEY)")
        with pytest.raises(SQLError) as missing:
            sql.execute("ALTER TABLE nope RENAME TO next")
        assert missing.value.code == "42P01"
        with pytest.raises(SQLError) as duplicate:
            sql.execute("ALTER TABLE t RENAME TO other")
        assert duplicate.value.code == "42P07"
        with pytest.raises(SQLError) as missing_column:
            sql.execute("ALTER TABLE t RENAME COLUMN nope TO next")
        assert missing_column.value.code == "42703"
        with pytest.raises(SQLError) as duplicate_column:
            sql.execute("ALTER TABLE t RENAME COLUMN name TO id")
        assert duplicate_column.value.code == "42701"
        with pytest.raises(SQLSyntaxError, match="schema-qualified"):
            sql.execute("ALTER TABLE t RENAME TO main.next")
        sql.execute("BEGIN")
        with pytest.raises(SQLError) as in_transaction:
            sql.execute("ALTER TABLE t RENAME TO next")
        assert in_transaction.value.code == "0A000"
        sql.execute("ROLLBACK")
    finally:
        sql.close_transaction()
        db.close()
