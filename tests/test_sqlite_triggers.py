"""SQ9: single-statement SQLite triggers."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError, parse
from mycelium_ext.connectors.http_api import HttpApiServer


def open_engine(path):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    if len(db) == 0:
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
        db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta"})
        db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma"})
    catalog = Catalog.from_store(
        db, table="documents", key="id", vector="embedding"
    )
    return db, Engine(db, catalog, dialect="sqlite")


@pytest.fixture()
def engine(tmp_path):
    db, engine = open_engine(tmp_path / "triggers.npz")
    engine.execute("ALTER TABLE documents ADD COLUMN audit TEXT")
    try:
        yield db, engine
    finally:
        db.close()


def test_after_update_trigger_and_catalog(engine):
    _, sql = engine
    assert sql.execute(
        "CREATE TRIGGER audit_title AFTER UPDATE ON documents "
        "WHEN OLD.title != NEW.title "
        "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
    ).tag == "CREATE TRIGGER"
    sql.execute("UPDATE documents SET title = 'ALPHA' WHERE id = 'a'")
    assert sql.execute(
        "SELECT id, title, audit FROM documents ORDER BY id"
    ).rows == (
        ("a", "ALPHA", "ALPHA"),
        ("b", "beta", None),
        ("c", "gamma", None),
    )
    result = sql.execute(
        "SELECT type, name, tbl_name, sql FROM sqlite_master "
        "WHERE type = 'trigger'"
    )
    assert result.rows[0][0:3] == ("trigger", "audit_title", "documents")
    assert "WHEN OLD.title != NEW.title" in result.rows[0][3]


def test_trigger_when_skips_and_drop_stops(engine):
    _, sql = engine
    sql.execute(
        "CREATE TRIGGER audit_title AFTER UPDATE ON documents "
        "WHEN OLD.title != NEW.title "
        "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
    )
    sql.execute("UPDATE documents SET audit = 'manual' WHERE id = 'a'")
    assert sql.execute("SELECT audit FROM documents WHERE id = 'a'").rows == (
        ("manual",),
    )
    assert sql.execute("DROP TRIGGER audit_title").tag == "DROP TRIGGER"
    sql.execute("UPDATE documents SET title = 'changed' WHERE id = 'a'")
    assert sql.execute("SELECT audit FROM documents WHERE id = 'a'").rows == (
        ("manual",),
    )


def test_trigger_persists_across_reopen(tmp_path):
    path = tmp_path / "triggers.npz"
    db, sql = open_engine(path)
    sql.execute("ALTER TABLE documents ADD COLUMN audit TEXT")
    sql.execute(
        "CREATE TRIGGER audit_title AFTER UPDATE ON documents "
        "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
    )
    db.close()

    db, sql = open_engine(path)
    try:
        assert list(sql.catalog.triggers) == ["audit_title"]
        sql.execute("UPDATE documents SET title = 'reopened' WHERE id = 'a'")
        assert sql.execute("SELECT audit FROM documents WHERE id = 'a'").rows == (
            ("reopened",),
        )
    finally:
        db.close()


def test_insert_and_delete_triggers(engine):
    db, sql = engine
    sql.execute(
        "CREATE TRIGGER upper_title AFTER INSERT ON documents "
        "BEGIN UPDATE documents SET audit = upper(NEW.title) WHERE id = NEW.id; END"
    )
    sql.execute(
        "INSERT INTO documents (id, embedding, tenant, title) "
        "VALUES ('d', '[0,0,0,1]', 't2', 'delta')"
    )
    assert sql.execute("SELECT audit FROM documents WHERE id = 'd'").rows == (
        ("DELTA",),
    )
    sql.execute(
        "CREATE TRIGGER before_delete BEFORE DELETE ON documents "
        "BEGIN SELECT OLD.id; END"
    )
    assert sql.execute("DELETE FROM documents WHERE id = 'd'").tag == "DELETE 1"
    assert sql.execute("SELECT id FROM documents WHERE id = 'd'").rows == ()
    sql.execute("DROP TABLE documents")
    assert db is not None
    assert sql.catalog.triggers == {}


def test_trigger_names_and_errors(engine):
    _, sql = engine
    sql.execute(
        "CREATE TRIGGER t1 AFTER INSERT ON documents BEGIN SELECT NEW.id; END"
    )
    assert sql.execute(
        "CREATE TRIGGER IF NOT EXISTS t1 AFTER INSERT ON documents "
        "BEGIN SELECT NEW.id; END"
    ).tag == "CREATE TRIGGER"
    with pytest.raises(SQLError) as error:
        sql.execute(
            "CREATE TRIGGER t1 AFTER INSERT ON documents "
            "BEGIN SELECT NEW.id; END"
        )
    assert error.value.code == "42P07"
    with pytest.raises(SQLError) as error:
        sql.execute(
            "CREATE TRIGGER missing AFTER INSERT ON nope "
            "BEGIN SELECT 1; END"
        )
    assert error.value.code == "42P01"
    with pytest.raises(SQLError) as error:
        sql.execute("DROP TRIGGER missing")
    assert error.value.code == "42P01"
    assert sql.execute("DROP TRIGGER IF EXISTS missing").tag == "DROP TRIGGER"


def test_trigger_requires_sqlite_and_one_statement():
    with pytest.raises(SQLSyntaxError):
        parse(
            "CREATE TRIGGER t1 AFTER INSERT ON documents BEGIN SELECT 1; END",
            dialect="postgres",
        )
    with pytest.raises(SQLSyntaxError):
        parse(
            "CREATE TRIGGER t1 AFTER INSERT ON documents BEGIN "
            "SELECT 1; SELECT 2; END",
            dialect="sqlite",
        )
    with pytest.raises(SQLSyntaxError):
        parse(
            "CREATE TRIGGER t1 INSTEAD OF INSERT ON documents "
            "BEGIN SELECT 1; END",
            dialect="sqlite",
        )
    with pytest.raises(SQLSyntaxError):
        parse(
            "CREATE TRIGGER t1 AFTER UPDATE OF title ON documents "
            "BEGIN SELECT 1; END",
            dialect="sqlite",
        )


def test_trigger_does_not_recurse_itself(engine):
    _, sql = engine
    sql.execute(
        "CREATE TRIGGER loop AFTER UPDATE ON documents "
        "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
    )
    assert sql.execute("UPDATE documents SET title = 'loop' WHERE id = 'a'").tag == "UPDATE 1"
    assert sql.execute("SELECT title, audit FROM documents WHERE id = 'a'").rows == (
        ("loop", "loop"),
    )


def call(api, method, path, body=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


def test_d1_trigger_create_and_query(tmp_path):
    db, _ = open_engine(tmp_path / "d1.npz")
    api = HttpApiServer(db)
    api.start()
    try:
        assert call(
            api,
            "POST",
            "/execute",
            {"sql": "ALTER TABLE documents ADD COLUMN audit TEXT"},
        )[0] == 200
        status, body = call(
            api,
            "POST",
            "/execute",
            {
                "sql": "CREATE TRIGGER audit_title AFTER UPDATE ON documents "
                "BEGIN UPDATE documents SET audit = NEW.title WHERE id = NEW.id; END"
            },
        )
        assert status == 200
        assert body["result"][0]["meta"]["changed_db"] is True
        status, body = call(
            api,
            "POST",
            "/execute",
            {"sql": "UPDATE documents SET title = 'd1' WHERE id = 'a'"},
        )
        assert status == 200
        status, body = call(
            api,
            "POST",
            "/query",
            {"sql": "SELECT audit FROM documents WHERE id = 'a'"},
        )
        assert status == 200
        assert body["result"][0]["results"] == [{"audit": "d1"}]
        status, body = call(
            api,
            "POST",
            "/execute",
            [
                {"sql": "CREATE TRIGGER t2 AFTER INSERT ON documents BEGIN SELECT 1; END"},
                {"sql": "SELECT 1"},
            ],
        )
        assert status == 400
        assert body["success"] is False
    finally:
        api.stop()
        db.close()
