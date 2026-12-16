"""SQLite composite primary and foreign keys."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def open_engine(path, **kwargs):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    return db, Engine(db, Catalog.from_store(db), dialect="sqlite", **kwargs)


def create_parts(engine):
    engine.execute(
        "CREATE TABLE parts ("
        "sku TEXT, region TEXT, name TEXT, embedding BLOB, "
        "PRIMARY KEY (sku, region))"
    )


def test_composite_primary_key_crud_and_reopen(tmp_path):
    path = tmp_path / "parts.npz"
    db, engine = open_engine(path)
    try:
        create_parts(engine)
        assert engine.execute("PRAGMA table_info(parts)").rows == (
            (0, "sku", "TEXT", 1, None, 1),
            (1, "region", "TEXT", 1, None, 2),
            (2, "name", "TEXT", 0, None, 0),
            (3, "embedding", "BLOB", 1, None, 0),
        )
        engine.execute(
            "INSERT INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'eu', 'A-EU', '[1,0]')"
        )
        engine.execute(
            "INSERT INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'us', 'A-US', '[0,1]')"
        )
        assert engine.execute(
            "SELECT sku, region, name FROM parts ORDER BY region"
        ).rows == (("a", "eu", "A-EU"), ("a", "us", "A-US"))
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO parts (sku, region, name, embedding) "
                "VALUES ('a', 'eu', 'dupe', '[1,0]')"
            )
        assert error.value.code == "23505"
        with pytest.raises(SQLError) as error:
            engine.execute("INSERT INTO parts (sku, name) VALUES ('b', 'missing')")
        assert error.value.code == "23502"
        assert engine.execute(
            "UPDATE parts SET region = 'apac', name = 'A-APAC' "
            "WHERE sku = 'a' AND region = 'eu'"
        ).tag == "UPDATE 1"
        assert engine.execute(
            "SELECT sku, region, name FROM parts ORDER BY region"
        ).rows == (("a", "apac", "A-APAC"), ("a", "us", "A-US"))
        assert engine.execute(
            "DELETE FROM parts WHERE sku = 'a' AND region = 'us'"
        ).tag == "DELETE 1"
    finally:
        engine.close_transaction()
        db.close()

    db, engine = open_engine(path)
    try:
        assert engine.execute(
            "SELECT sku, region, name FROM parts"
        ).rows == (("a", "apac", "A-APAC"),)
        assert engine.execute("PRAGMA table_info(parts)").rows[1][5] == 2
    finally:
        engine.close_transaction()
        db.close()


def test_composite_foreign_key_cascade_and_update(tmp_path):
    db, engine = open_engine(tmp_path / "fk.npz")
    try:
        engine.execute(
            "CREATE TABLE parents (a TEXT, b TEXT, name TEXT, PRIMARY KEY (a, b))"
        )
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, pa TEXT, pb TEXT, name TEXT, "
            "FOREIGN KEY (pa, pb) REFERENCES parents(a, b) "
            "ON DELETE CASCADE ON UPDATE CASCADE)"
        )
        assert engine.execute("PRAGMA foreign_key_list(children)").rows == (
            (0, 0, "parents", "pa", "a", "CASCADE", "CASCADE", "NONE"),
            (0, 1, "parents", "pb", "b", "CASCADE", "CASCADE", "NONE"),
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("INSERT INTO parents (a, b, name) VALUES ('x', 'y', 'P')")
        engine.execute(
            "INSERT INTO children (id, pa, pb, name) VALUES ('c', 'x', 'y', 'C')"
        )
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO children (id, pa, pb) VALUES ('d', 'x', 'missing')"
            )
        assert error.value.code == "23503"
        assert engine.execute("PRAGMA foreign_key_check").rows == ()
        engine.execute(
            "UPDATE parents SET b = 'z' WHERE a = 'x' AND b = 'y'"
        )
        assert engine.execute("SELECT pa, pb FROM children").rows == (("x", "z"),)
        engine.execute("DELETE FROM parents WHERE a = 'x' AND b = 'z'")
        assert engine.execute("SELECT id FROM children").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_composite_foreign_key_set_null_and_deferred(tmp_path):
    db, engine = open_engine(tmp_path / "deferred.npz")
    try:
        engine.execute(
            "CREATE TABLE parents (a TEXT, b TEXT, PRIMARY KEY (a, b))"
        )
        engine.execute(
            "CREATE TABLE children ("
            "id TEXT PRIMARY KEY, pa TEXT, pb TEXT, "
            "FOREIGN KEY (pa, pb) REFERENCES parents(a, b) "
            "ON DELETE SET NULL DEFERRABLE INITIALLY DEFERRED)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute("BEGIN")
        engine.execute("INSERT INTO children (id, pa, pb) VALUES ('c', 'x', 'y')")
        engine.execute("INSERT INTO parents (a, b) VALUES ('x', 'y')")
        assert engine.execute("COMMIT").tag == "COMMIT"
        engine.execute("DELETE FROM parents WHERE a = 'x' AND b = 'y'")
        assert engine.execute("SELECT pa, pb FROM children").rows == ((None, None),)
    finally:
        engine.close_transaction()
        db.close()


def test_composite_self_referential_delete_cascade(tmp_path):
    db, engine = open_engine(tmp_path / "tree.npz")
    try:
        engine.execute(
            "CREATE TABLE tree ("
            "tenant TEXT, id TEXT, parent_tenant TEXT, parent_id TEXT, "
            "PRIMARY KEY (tenant, id), "
            "FOREIGN KEY (parent_tenant, parent_id) "
            "REFERENCES tree(tenant, id) ON DELETE CASCADE)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        engine.execute(
            "INSERT INTO tree (tenant, id) VALUES ('t', 'root')"
        )
        engine.execute(
            "INSERT INTO tree (tenant, id, parent_tenant, parent_id) "
            "VALUES ('t', 'child', 't', 'root')"
        )
        engine.execute(
            "INSERT INTO tree (tenant, id, parent_tenant, parent_id) "
            "VALUES ('t', 'grandchild', 't', 'child')"
        )
        engine.execute("DELETE FROM tree WHERE tenant = 't' AND id = 'root'")
        assert engine.execute("SELECT id FROM tree").rows == ()
    finally:
        engine.close_transaction()
        db.close()


def test_composite_key_rejects_autoincrement_and_bad_fk(tmp_path):
    db, engine = open_engine(tmp_path / "bad.npz")
    try:
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE bad (a INTEGER AUTOINCREMENT, b TEXT, PRIMARY KEY (a, b))"
            )
        assert error.value.code == "0A000"
        engine.execute(
            "CREATE TABLE parents (a TEXT, b TEXT, PRIMARY KEY (a, b))"
        )
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE children ("
                "id TEXT PRIMARY KEY, pa TEXT, pb TEXT, "
                "FOREIGN KEY (pa, pb) REFERENCES parents(a))"
            )
        assert error.value.code == "0A000"
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE wrong ("
                "id TEXT PRIMARY KEY, pa TEXT, pb TEXT, "
                "FOREIGN KEY (pa, pb) REFERENCES parents(b, a))"
            )
        assert error.value.code == "0A000"
    finally:
        engine.close_transaction()
        db.close()


def test_composite_on_conflict_rowid_and_schema_version(tmp_path):
    path = tmp_path / "conflict.npz"
    db, engine = open_engine(path)
    try:
        create_parts(engine)
        engine.execute(
            "INSERT INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'eu', 'old', '[1,0]')"
        )
        assert engine.execute(
            "SELECT rowid FROM parts WHERE sku = 'a' AND region = 'eu'"
        ).rows == (("a",),)
        assert engine.execute(
            "INSERT INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'eu', 'ignored', '[1,0]') ON CONFLICT DO NOTHING"
        ).tag == "INSERT 0 0"
        assert engine.execute(
            "INSERT INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'eu', 'updated', '[1,0]') "
            "ON CONFLICT (sku, region) DO UPDATE SET name = excluded.name"
        ).tag == "INSERT 0 1"
        assert engine.execute(
            "INSERT OR REPLACE INTO parts (sku, region, name, embedding) "
            "VALUES ('a', 'eu', 'replaced', '[0,1]')"
        ).tag == "INSERT 0 1"
        assert engine.execute(
            "SELECT name FROM parts WHERE sku = 'a' AND region = 'eu'"
        ).rows == (("replaced",),)
    finally:
        engine.close_transaction()
        db.close()

    schema = json.loads(Path(str(path) + ".schema.json").read_text())
    parts = next(table for table in schema["tables"] if table["name"] == "parts")
    assert schema["version"] == 3
    assert parts["key_columns"] == ["sku", "region"]


def test_old_schema_without_key_columns_still_reads(tmp_path):
    path = tmp_path / "legacy.npz"
    db, engine = open_engine(path)
    try:
        engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, body TEXT)")
        engine.execute("INSERT INTO notes (id, body) VALUES ('n', 'hello')")
    finally:
        engine.close_transaction()
        db.close()

    schema_path = Path(str(path) + ".schema.json")
    payload = json.loads(schema_path.read_text())
    payload["version"] = 2
    for table in payload["tables"]:
        table.pop("key_columns", None)
    schema_path.write_text(json.dumps(payload))

    db, engine = open_engine(path)
    try:
        assert engine.execute("SELECT id, body FROM notes").rows == (("n", "hello"),)
        engine.execute("INSERT INTO notes (id, body) VALUES ('m', 'world')")
        assert engine.execute("SELECT id FROM notes ORDER BY id").rows == (
            ("m",),
            ("n",),
        )
        engine.catalog.save_schema()
    finally:
        engine.close_transaction()
        db.close()

    migrated = json.loads(schema_path.read_text())
    assert migrated["version"] == 3
    notes = next(table for table in migrated["tables"] if table["name"] == "notes")
    assert notes["key_columns"] == ["id"]
