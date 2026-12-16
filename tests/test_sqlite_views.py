"""SQ8: read-only SQLite views."""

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


def open_engine(path, dialect="sqlite"):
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
    return db, Engine(db, catalog, dialect=dialect)


@pytest.fixture()
def engine(tmp_path):
    db, engine = open_engine(tmp_path / "views.npz")
    try:
        yield db, engine
    finally:
        db.close()


def test_create_view_select_and_catalog(engine):
    _, sql = engine
    result = sql.execute(
        "CREATE VIEW t1 AS SELECT id, title FROM documents "
        "WHERE tenant = 't1'"
    )
    assert result.tag == "CREATE VIEW"
    result = sql.execute("SELECT id, title FROM t1 ORDER BY id")
    assert result.rows == (("a", "alpha"), ("b", "beta"))
    result = sql.execute(
        "SELECT type, name, sql FROM sqlite_master WHERE type = 'view'"
    )
    assert result.rows[0][0:2] == ("view", "t1")
    assert "WHERE tenant = 't1'" in result.rows[0][2]


def test_view_persists_across_reopen_and_drop(tmp_path):
    path = tmp_path / "views.npz"
    db, sql = open_engine(path)
    sql.execute("CREATE VIEW t1 AS SELECT id FROM documents")
    db.close()

    db, sql = open_engine(path)
    try:
        assert sql.execute("SELECT id FROM t1 ORDER BY id").rows == (
            ("a",),
            ("b",),
            ("c",),
        )
        assert sql.execute("DROP VIEW t1").tag == "DROP VIEW"
        with pytest.raises(SQLError) as error:
            sql.execute("SELECT * FROM t1")
        assert error.value.code == "42P01"
    finally:
        db.close()


def test_view_column_list_and_nested_view(engine):
    _, sql = engine
    sql.execute(
        "CREATE VIEW t1 (key, label) AS SELECT id, title FROM documents"
    )
    assert sql.execute("SELECT key, label FROM t1 WHERE key = 'a'").rows == (
        ("a", "alpha"),
    )
    sql.execute("CREATE VIEW t2 AS SELECT label FROM t1 WHERE key = 'b'")
    assert sql.execute("SELECT * FROM t2").rows == (("beta",),)


def test_view_if_not_exists_and_name_collisions(engine):
    _, sql = engine
    sql.execute("CREATE VIEW t1 AS SELECT id FROM documents")
    assert sql.execute("CREATE VIEW IF NOT EXISTS t1 AS SELECT id FROM documents").tag == "CREATE VIEW"
    with pytest.raises(SQLError) as error:
        sql.execute("CREATE VIEW t1 AS SELECT id FROM documents")
    assert error.value.code == "42P07"
    with pytest.raises(SQLError) as error:
        sql.execute("CREATE VIEW documents AS SELECT id FROM documents")
    assert error.value.code == "42P07"
    with pytest.raises(SQLError) as error:
        sql.execute("DROP VIEW missing")
    assert error.value.code == "42P01"
    assert sql.execute("DROP VIEW IF EXISTS missing").tag == "DROP VIEW"


def test_view_accepts_set_operations_and_recursive_ctes(engine):
    _, sql = engine
    sql.execute(
        "CREATE VIEW both AS "
        "SELECT id FROM documents WHERE tenant = 't1' "
        "UNION ALL "
        "SELECT id FROM documents WHERE tenant = 't2'"
    )
    assert sql.execute("SELECT id FROM both ORDER BY id").rows == (
        ("a",),
        ("b",),
        ("c",),
    )
    sql.execute(
        "CREATE VIEW nums AS WITH RECURSIVE t(n) AS ("
        "SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 3"
        ") SELECT n FROM t"
    )
    assert sql.execute("SELECT n FROM nums ORDER BY n").rows == (
        (1,),
        (2,),
        (3,),
    )


def test_view_cycles_fail_closed(engine):
    _, sql = engine
    sql.execute("CREATE VIEW t1 AS SELECT * FROM t2")
    sql.execute("CREATE VIEW t2 AS SELECT * FROM t1")
    with pytest.raises(SQLError) as error:
        sql.execute("SELECT * FROM t1")
    assert "circular" in str(error.value)


@pytest.mark.parametrize("dialect", ["postgres", "mysql"])
def test_views_are_supported_across_dialects(tmp_path, dialect):
    path = tmp_path / f"{dialect}-views.npz"
    db, sql = open_engine(path, dialect=dialect)
    try:
        assert (
            sql.execute(
                "CREATE VIEW t1 AS SELECT id, title FROM documents "
                "WHERE tenant = 't1'"
            ).tag
            == "CREATE VIEW"
        )
        assert sql.execute("SELECT id, title FROM t1 ORDER BY id").rows == (
            ("a", "alpha"),
            ("b", "beta"),
        )
        assert (
            "public",
            "t1",
            "VIEW",
        ) in sql.execute(
            "SELECT table_schema, table_name, table_type "
            "FROM information_schema.tables"
        ).rows
        assert sql.execute("CREATE VIEW IF NOT EXISTS t1 AS SELECT 1").tag == (
            "CREATE VIEW"
        )
        with pytest.raises(SQLError) as error:
            sql.execute("CREATE VIEW t1 AS SELECT 1")
        assert error.value.code == "42P07"
        assert sql.execute("DROP VIEW t1").tag == "DROP VIEW"
        with pytest.raises(SQLError) as error:
            sql.execute("SELECT * FROM t1")
        assert error.value.code == "42P01"
    finally:
        db.close()


def test_views_parse_across_dialects():
    for dialect in ("postgres", "mysql", "sqlite"):
        assert parse("CREATE VIEW t1 AS SELECT 1", dialect=dialect)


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


def test_d1_create_and_query_view(tmp_path):
    db, _ = open_engine(tmp_path / "d1.npz")
    api = HttpApiServer(db)
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/execute",
            {"sql": "CREATE VIEW t1 AS SELECT id, title FROM documents WHERE tenant = 't1'"},
        )
        assert status == 200
        assert body["result"][0]["meta"]["changed_db"] is True
        status, body = call(
            api, "POST", "/query", {"sql": "SELECT id, title FROM t1 ORDER BY id"}
        )
        assert status == 200
        assert body["result"][0]["results"] == [
            {"id": "a", "title": "alpha"},
            {"id": "b", "title": "beta"},
        ]
        status, body = call(
            api,
            "POST",
            "/execute",
            [
                {"sql": "CREATE VIEW t2 AS SELECT id FROM documents"},
                {"sql": "SELECT id FROM t2"},
            ],
        )
        assert status == 400
        assert body["success"] is False
    finally:
        api.stop()
        db.close()
