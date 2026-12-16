"""SQ10: native in-process SQLite connector."""

from __future__ import annotations

import pytest

from mycelium import DatabaseLockedError
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.connectors import connector_matrix, get_connector


def connect(path, **options):
    return get_connector("embedded").connect(path, dim=4, **options)


def schema(session):
    session.execute(
        "CREATE TABLE documents ("
        "id TEXT PRIMARY KEY, embedding BLOB, tenant TEXT, title TEXT)"
    )


def insert(session, key, title):
    return session.execute(
        "INSERT INTO documents (id, embedding, tenant, title) "
        f"VALUES ('{key}', '[1,0,0,0]', 't1', '{title}')"
    )


def test_embedded_session_crud_and_persistence(tmp_path):
    path = tmp_path / "embedded.npz"
    session = connect(path)
    try:
        schema(session)
        assert insert(session, "a", "alpha").tag == "INSERT 0 1"
        session.execute("UPDATE documents SET title = 'ALPHA' WHERE id = 'a'")
        assert session.query(
            "SELECT id, title FROM documents ORDER BY id"
        ).rows == (("a", "ALPHA"),)
        assert session.describe()["connector"] == "sql.embedded"
        assert session.describe()["adapter"] == "sql.sqlite"
        assert session.describe()["dialect"] == "sqlite"
    finally:
        session.close()
    assert session.closed
    assert path.exists()

    reopened = connect(path, readonly=True)
    try:
        assert reopened.query("SELECT id, title FROM documents").rows == (
            ("a", "ALPHA"),
        )
    finally:
        reopened.close()


def test_embedded_transaction_commit_and_rollback(tmp_path):
    session = connect(tmp_path / "transactions.npz")
    schema(session)
    with session.transaction():
        insert(session, "a", "alpha")
    with pytest.raises(RuntimeError):
        with session.transaction():
            insert(session, "b", "beta")
            raise RuntimeError("abort")
    assert session.query("SELECT id FROM documents ORDER BY id").rows == (("a",),)
    session.execute("BEGIN")
    insert(session, "c", "gamma")
    session.rollback()
    assert session.query("SELECT id FROM documents ORDER BY id").rows == (("a",),)
    session.execute("BEGIN")
    insert(session, "c", "gamma")
    session.commit()
    assert session.query("SELECT id FROM documents ORDER BY id").rows == (
        ("a",),
        ("c",),
    )
    session.close()


def test_embedded_views_and_triggers(tmp_path):
    session = connect(tmp_path / "ddl.npz")
    try:
        schema(session)
        session.execute("ALTER TABLE documents ADD COLUMN audit TEXT")
        session.execute(
            "CREATE VIEW t1 AS SELECT id, title FROM documents WHERE tenant = 't1'"
        )
        session.execute(
            "CREATE TRIGGER audit_title AFTER UPDATE ON documents "
            "WHEN OLD.title != NEW.title "
            "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
        )
        insert(session, "a", "alpha")
        session.execute("UPDATE documents SET title = 'ALPHA' WHERE id = 'a'")
        assert session.query("SELECT id, title FROM t1").rows == (("a", "ALPHA"),)
        assert session.query(
            "SELECT title, audit FROM documents WHERE id = 'a'"
        ).rows == (("ALPHA", "ALPHA"),)
        assert session.query(
            "SELECT type, name, tbl_name FROM sqlite_master "
            "WHERE type = 'trigger'"
        ).rows == (("trigger", "audit_title", "documents"),)
        session.execute("DROP TRIGGER audit_title")
        session.execute("DROP VIEW t1")
    finally:
        session.close()


def test_embedded_readonly_and_closed_errors(tmp_path):
    path = tmp_path / "readonly.npz"
    writer = connect(path)
    schema(writer)
    insert(writer, "a", "alpha")
    writer.close()

    reader = connect(path, readonly=True)
    try:
        assert reader.query("SELECT id FROM documents").rows == (("a",),)
        with pytest.raises(SQLError) as error:
            insert(reader, "b", "beta")
        assert error.value.code == "25006"
    finally:
        reader.close()
    with pytest.raises(SQLError) as error:
        reader.execute("SELECT 1")
    assert error.value.code == "08003"


def test_embedded_one_writer_and_context_manager(tmp_path):
    path = tmp_path / "lock.npz"
    session = connect(path)
    try:
        schema(session)
        with pytest.raises(DatabaseLockedError, match="locked"):
            connect(path)
    finally:
        session.close()

    with connect(path) as reopened:
        assert reopened.query("SELECT count(*) FROM documents").rows == ((0,),)
    assert reopened.closed
    with connect(path) as writable:
        insert(writable, "a", "alpha")


def test_embedded_connector_is_in_process_and_matrixed():
    connector = get_connector("embedded")
    assert connector.id == "sql.embedded"
    assert connector.spec.transport == "in-process"
    assert connector.spec.default_port is None
    assert connector.spec.default_adapter == "sql.sqlite"
    assert connector.health() == {
        "enabled": True,
        "dialect": "sqlite",
        "transport": "in-process",
        "server": False,
    }
    with pytest.raises(NotImplementedError, match="connect"):
        connector.create_server(None)
    with pytest.raises(ValueError, match="SQLite"):
        connector.connect("/tmp/unused.npz", dialect="postgres")
    pairs = {
        (pair["connector"], pair["adapter"]): pair
        for pair in connector_matrix()
    }
    pair = pairs[("sql.embedded", "sql.sqlite")]
    assert pair["status"] == "supported"
    assert pair["default"] is True
    assert pairs[("sql.embedded", "sql.postgres")]["status"] == "not-supported"


def test_embedded_attach_closes_with_session(tmp_path):
    other = tmp_path / "attached.npz"
    writer = connect(other)
    schema(writer)
    insert(writer, "a", "attached")
    writer.close()

    with connect(tmp_path / "main.npz") as session:
        schema(session)
        insert(session, "a", "alpha")
        session.execute("ATTACH DATABASE ? AS other", [str(other)])
        assert session.describe()["attached"] == ["other"]
        assert session.query("SELECT title FROM other.documents").rows == (
            ("attached",),
        )

    reopened = connect(other)
    try:
        assert reopened.query("SELECT title FROM documents").rows == (
            ("attached",),
        )
    finally:
        reopened.close()


def test_embedded_pragma_setters_persist(tmp_path):
    path = tmp_path / "pragma.npz"
    with connect(path) as session:
        schema(session)
        insert(session, "a", "alpha")
        session.execute("PRAGMA user_version = 7")
        session.execute("PRAGMA journal_mode = WAL")
        assert session.query("PRAGMA user_version").rows == ((7,),)
        assert session.query("PRAGMA journal_mode").rows == (("wal",),)

    reopened = connect(path, readonly=True)
    try:
        assert reopened.query("PRAGMA user_version").rows == ((7,),)
        assert reopened.query("PRAGMA journal_mode").rows == (("wal",),)
    finally:
        reopened.close()
