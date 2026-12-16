"""SQ3: SQLite catalog, rowid, changes(), and PRAGMA."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


def _open(path, **options):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        **options,
    )


def _engine(db, dialect="sqlite"):
    return Engine(db, Catalog.from_store(db), dialect=dialect)


def _create(engine):
    engine.execute(
        "CREATE TABLE documents ("
        "id TEXT PRIMARY KEY, embedding BLOB, tenant TEXT, title TEXT)"
    )


def test_sqlite_master_lists_table_and_primary_key_index(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = _engine(db)
        _create(engine)
        engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title) "
            "VALUES ('a', '[1,0,0,0]', 't1', 'alpha')"
        )
        assert engine.execute(
            "SELECT type, name, tbl_name FROM sqlite_master ORDER BY name"
        ).rows == (
            ("table", "documents", "documents"),
            ("index", "documents_pkey", "documents"),
        )
        assert engine.execute(
            "SELECT type, name FROM sqlite_schema WHERE type = 'table'"
        ).rows == (("table", "documents"),)
        sql = engine.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table'"
        ).rows[0][0]
        assert sql.startswith('CREATE TABLE "documents"')
        assert '"id" TEXT PRIMARY KEY' in sql
        assert '"embedding" BLOB' in sql
    finally:
        db.close()


def test_sqlite_master_is_sqlite_only(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = _engine(db, dialect="postgres")
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT name FROM sqlite_master")
        assert error.value.code == "42P01"
    finally:
        db.close()


def test_rowid_maps_to_primary_key_without_leaking_into_star(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = _engine(db)
        _create(engine)
        engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title) VALUES "
            "('a', '[1,0,0,0]', 't1', 'alpha'), "
            "('b', '[0,1,0,0]', 't2', 'beta')"
        )
        assert engine.execute(
            "SELECT rowid, id FROM documents ORDER BY id"
        ).rows == (("a", "a"), ("b", "b"))
        assert engine.execute(
            "SELECT documents.rowid, id FROM documents WHERE rowid = 'b'"
        ).rows == (("b", "b"),)
        star = engine.execute("SELECT * FROM documents ORDER BY id")
        assert [column.name for column in star.columns] == [
            "id",
            "embedding",
            "tenant",
            "title",
        ]
        assert len(star.rows[0]) == 4
        engine.execute(
            "UPDATE documents SET title = 'beta2' WHERE rowid = 'b'"
        )
        _, payload = db.get("b")
        assert "rowid" not in payload
        assert payload["title"] == "beta2"
        engine.execute("DELETE FROM documents WHERE rowid = 'a'")
        assert "a" not in db
    finally:
        db.close()


def test_rowid_is_sqlite_only(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"tenant": "t1"})
        engine = _engine(db, dialect="postgres")
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT rowid FROM documents")
        assert error.value.code == "42703"
    finally:
        db.close()


def test_postgres_update_preserves_a_payload_field_named_rowid(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"rowid": "payload", "title": "alpha"})
        engine = _engine(db, dialect="postgres")
        engine.execute("UPDATE documents SET title = 'beta' WHERE id = 'a'")
        _, payload = db.get("a")
        assert payload["rowid"] == "payload"
        assert payload["title"] == "beta"
    finally:
        db.close()


def test_last_insert_rowid_and_changes(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = _engine(db)
        _create(engine)
        assert engine.execute("SELECT last_insert_rowid()").rows == ((0,),)
        assert engine.execute("SELECT changes()").rows == ((0,),)
        engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title) VALUES "
            "('a', '[1,0,0,0]', 't1', 'alpha'), "
            "('b', '[0,1,0,0]', 't2', 'beta')"
        )
        assert engine.execute("SELECT last_insert_rowid()").rows == (("b",),)
        assert engine.execute("SELECT changes()").rows == ((2,),)
        engine.execute("UPDATE documents SET title = 'beta2' WHERE id = 'b'")
        assert engine.execute("SELECT changes()").rows == ((1,),)
        engine.execute(
            "INSERT OR IGNORE INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'ignored')"
        )
        assert engine.execute("SELECT last_insert_rowid()").rows == (("b",),)
        assert engine.execute("SELECT changes()").rows == ((0,),)
        engine.execute("DELETE FROM documents WHERE id = 'a'")
        assert engine.execute("SELECT changes()").rows == ((1,),)
    finally:
        db.close()


def test_changes_counts_conflict_update(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = _engine(db)
        _create(engine)
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'alpha')"
        )
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'alpha2') "
            "ON CONFLICT (id) DO UPDATE SET title = excluded.title"
        )
        assert engine.execute("SELECT changes()").rows == ((1,),)
        assert engine.execute("SELECT last_insert_rowid()").rows == (("a",),)
    finally:
        db.close()


def test_pragma_table_info_index_list_and_database_list(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = _open(path)
    try:
        engine = _engine(db)
        engine.execute(
            "CREATE TABLE documents ("
            "id TEXT PRIMARY KEY, embedding BLOB, tenant TEXT NOT NULL, title TEXT)"
        )
        info = engine.execute("PRAGMA table_info(documents)")
        assert [column.name for column in info.columns] == [
            "cid",
            "name",
            "type",
            "notnull",
            "dflt_value",
            "pk",
        ]
        assert info.rows == (
            (0, "id", "TEXT", 1, None, 1),
            (1, "embedding", "BLOB", 1, None, 0),
            (2, "tenant", "TEXT", 1, None, 0),
            (3, "title", "TEXT", 0, None, 0),
        )
        assert engine.execute("PRAGMA table_info = documents").rows == info.rows
        assert engine.execute("PRAGMA table_info('documents')").rows == info.rows
        assert engine.execute("PRAGMA table_info(missing)").rows == ()
        assert engine.execute("PRAGMA index_list(documents)").rows == (
            (0, "documents_pkey", 1, "pk", 0),
        )
        assert engine.execute("PRAGMA index_list(missing)").rows == ()
        databases = engine.execute("PRAGMA database_list")
        assert databases.rows == ((0, "main", str(path)),)
    finally:
        db.close()


def test_pragma_table_info_inferred_schema(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
        engine = _engine(db)
        rows = engine.execute("PRAGMA table_info(documents)").rows
        names = [row[1] for row in rows]
        assert names == ["id", "embedding", "tenant", "title"]
        assert [row[5] for row in rows] == [1, 0, 0, 0]
    finally:
        db.close()


def test_pragma_is_sqlite_only_and_unknown_pragmas_fail(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        for dialect in ("postgres", "mysql"):
            engine = _engine(db, dialect=dialect)
            with pytest.raises(SQLSyntaxError):
                engine.execute("PRAGMA database_list")
        engine = _engine(db)
        with pytest.raises(SQLError) as error:
            engine.execute("PRAGMA no_such_pragma")
        assert error.value.code == "0A000"
    finally:
        db.close()
