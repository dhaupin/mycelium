"""SQ4: D1-style SQLite HTTP endpoints."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def make_db(tmp_path, readonly=False):
    path = tmp_path / "d1.npz"
    if not path.exists():
        db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
        db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta"})
        db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma"})
        db.close()
    return MyceliumDB.open(path, readonly=readonly)


def call(api, method, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        response = urllib.request.urlopen(request)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


@pytest.fixture()
def server(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        yield api, db
    finally:
        api.stop()
        db.close()


def test_d1_query_and_execute_shape(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/query",
        {
            "sql": "SELECT id, title FROM documents WHERE tenant = ? ORDER BY id",
            "params": ["t1"],
        },
    )
    assert status == 200
    assert body["success"] is True
    assert body["errors"] == []
    assert body["messages"] == []
    assert len(body["result"]) == 1
    page = body["result"][0]
    assert page["success"] is True
    assert page["results"] == [
        {"id": "a", "title": "alpha"},
        {"id": "b", "title": "beta"},
    ]
    meta = page["meta"]
    assert meta["changed_db"] is False
    assert meta["changes"] == 0
    assert meta["last_row_id"] == 0
    assert meta["rows_read"] == 2
    assert meta["rows_written"] == 0
    assert isinstance(meta["duration"], float)
    assert meta["timings"]["sql_duration_ms"] >= 0
    assert isinstance(meta["size_after"], int)

    status, body = call(
        api,
        "POST",
        "/execute",
        {
            "sql": "INSERT INTO documents (id, embedding, title) "
            "VALUES (?, ?, ?)",
            "params": ["d", "[0,0,0,1]", "delta"],
        },
    )
    assert status == 200
    page = body["result"][0]
    assert page["results"] == []
    assert page["meta"]["changed_db"] is True
    assert page["meta"]["changes"] == 1
    assert page["meta"]["last_row_id"] == "d"
    assert page["meta"]["rows_written"] == 1
    assert page["meta"]["rows_read"] == 0

    status, body = call(
        api, "POST", "/query", {"sql": "SELECT title FROM documents WHERE id = 'd'"}
    )
    assert status == 200
    assert body["result"][0]["results"] == [{"title": "delta"}]


def test_d1_catalog_pragma_and_rowid(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/query",
        {"sql": "SELECT type, name FROM sqlite_master ORDER BY name"},
    )
    assert status == 200
    assert body["result"][0]["results"] == [
        {"type": "table", "name": "documents"},
        {"type": "index", "name": "documents_pkey"},
    ]

    status, body = call(
        api, "POST", "/query", {"sql": "PRAGMA table_info(documents)"}
    )
    assert status == 200
    rows = body["result"][0]["results"]
    assert [row["name"] for row in rows] == ["id", "embedding", "tenant", "title"]
    assert rows[0]["pk"] == 1
    assert rows[1]["type"] == "BLOB"

    status, body = call(
        api,
        "POST",
        "/query",
        {"sql": "SELECT rowid, id FROM documents WHERE rowid = 'b'"},
    )
    assert status == 200
    assert body["result"][0]["results"] == [{"rowid": "b", "id": "b"}]


def test_d1_meta_tracks_changes_and_ignored_inserts(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "UPDATE documents SET title = 'beta2' WHERE id = 'b'"},
    )
    assert status == 200
    assert body["result"][0]["meta"]["changes"] == 1
    assert body["result"][0]["meta"]["last_row_id"] == 0
    assert body["result"][0]["meta"]["changed_db"] is True

    status, body = call(
        api,
        "POST",
        "/execute",
        {
            "sql": "INSERT OR IGNORE INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'ignored')"
        },
    )
    assert status == 200
    assert body["result"][0]["meta"]["changes"] == 0
    assert body["result"][0]["meta"]["changed_db"] is False
    assert body["result"][0]["meta"]["last_row_id"] == 0

    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "DELETE FROM documents WHERE id = 'c'"},
    )
    assert status == 200
    assert body["result"][0]["meta"]["changes"] == 1
    assert body["result"][0]["meta"]["changed_db"] is True


def test_d1_syntax_errors_report_a_sqlstate(server):
    api, _ = server
    status, body = call(api, "POST", "/query", {"sql": "SELEC 1"})
    assert status == 400
    assert body["success"] is False
    assert body["errors"][0]["code"] == "42601"

    # SQLite divides by zero to NULL instead of raising.
    status, body = call(api, "POST", "/query", {"sql": "SELECT 1/0 AS x"})
    assert status == 200
    assert body["result"][0]["results"] == [{"x": None}]


def test_d1_errors_and_batch(server):
    api, _ = server
    status, body = call(
        api, "POST", "/query", {"sql": "SELECT * FROM missing"}
    )
    assert status == 400
    assert body["success"] is False
    assert body["result"] is None
    assert body["errors"][0]["code"] == "42P01"

    status, body = call(
        api,
        "POST",
        "/query",
        [{"sql": "SELECT 1 AS one"}, {"sql": "SELECT 2 AS two"}],
    )
    assert status == 200
    assert body["success"] is True
    assert len(body["result"]) == 2
    assert body["result"][0]["results"] == [{"one": 1}]
    assert body["result"][1]["results"] == [{"two": 2}]
    assert [page["meta"]["rows_read"] for page in body["result"]] == [1, 1]

    status, body = call(
        api,
        "POST",
        "/execute",
        [
            {
                "sql": "INSERT INTO documents (id, embedding, title) "
                "VALUES ('g', '[0,0,0,1]', 'gamma2')"
            },
            {"sql": "SELECT title FROM documents WHERE id = 'g'"},
        ],
    )
    assert status == 200
    assert body["result"][0]["meta"]["changes"] == 1
    assert body["result"][0]["meta"]["changed_db"] is True
    assert body["result"][1]["results"] == [{"title": "gamma2"}]

    status, body = call(api, "POST", "/query", [])
    assert status == 400
    assert body["success"] is False
    assert "at least one" in body["errors"][0]["message"]

    status, body = call(
        api, "POST", "/query", [{"sql": "SELECT 1"}, "bad"]
    )
    assert status == 400
    assert body["success"] is False
    assert "objects" in body["errors"][0]["message"]

    status, body = call(
        api, "POST", "/query", [{"sql": "SELECT 1"}] * 101
    )
    assert status == 400
    assert body["success"] is False
    assert "at most 100" in body["errors"][0]["message"]

    status, body = call(api, "POST", "/query", {"sql": "BEGIN"})
    assert status == 400
    assert body["success"] is False

    status, body = call(
        api, "POST", "/query", {"sql": "SELECT 1", "params": "bad"}
    )
    assert status == 400
    assert body["success"] is False

    status, body = call(
        api, "POST", "/query", {"sql": "EXPLAIN SELECT 1"}
    )
    assert status == 400
    assert body["success"] is False


def test_d1_batch_is_atomic(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/execute",
        [
            {
                "sql": "INSERT INTO documents (id, embedding, title) "
                "VALUES ('h', '[0,0,0,1]', 'eta')"
            },
            {
                "sql": "INSERT INTO documents (id, embedding, title) "
                "VALUES ('a', '[1,0,0,0]', 'duplicate')"
            },
        ],
    )
    assert status == 400
    assert body["success"] is False
    assert body["result"] is None

    status, body = call(
        api, "POST", "/query", {"sql": "SELECT title FROM documents WHERE id = 'h'"}
    )
    assert status == 200
    assert body["result"][0]["results"] == []
    status, body = call(
        api, "POST", "/query", {"sql": "SELECT title FROM documents WHERE id = 'a'"}
    )
    assert body["result"][0]["results"] == [{"title": "alpha"}]


def test_d1_batch_rejects_ddl_and_single_ddl_runs(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/execute",
        [
            {
                "sql": "CREATE TABLE extra (id TEXT PRIMARY KEY, embedding BLOB)"
            },
            {"sql": "SELECT 1"},
        ],
    )
    assert status == 400
    assert body["success"] is False
    assert "DDL is not supported in a D1 batch" in body["errors"][0]["message"]
    status, body = call(
        api,
        "POST",
        "/query",
        {"sql": "SELECT name FROM sqlite_master WHERE name = 'extra'"},
    )
    assert body["result"][0]["results"] == []

    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "CREATE INDEX extra_idx ON documents (title)"},
    )
    assert status == 200
    assert body["result"][0]["meta"]["changed_db"] is True
    status, body = call(
        api,
        "POST",
        "/query",
        {"sql": "SELECT name FROM sqlite_master WHERE name = 'extra_idx'"},
    )
    assert body["result"][0]["results"] == [{"name": "extra_idx"}]


def test_d1_scoped_auth_and_readonly(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, api_keys={"reader": "read", "writer": "write"})
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/query",
            {"sql": "SELECT id FROM documents ORDER BY id"},
            token="reader",
        )
        assert status == 200
        assert body["success"] is True
        status, body = call(
            api,
            "POST",
            "/execute",
            {
                "sql": "INSERT INTO documents (id, embedding) "
                "VALUES ('e', '[0,0,0,1]')"
            },
            token="reader",
        )
        assert status == 403
        assert body["success"] is False
        assert body["errors"][0]["code"] == "42501"
        status, body = call(
            api,
            "POST",
            "/execute",
            {
                "sql": "INSERT INTO documents (id, embedding) "
                "VALUES ('e', '[0,0,0,1]')"
            },
            token="writer",
        )
        assert status == 200
        assert body["result"][0]["meta"]["changes"] == 1
    finally:
        api.stop()
        db.close()

    db = make_db(tmp_path, readonly=True)
    api = HttpApiServer(db)
    api.start()
    try:
        assert call(api, "POST", "/query", {"sql": "SELECT 1"})[0] == 200
        status, body = call(
            api,
            "POST",
            "/execute",
            {
                "sql": "INSERT INTO documents (id, embedding) "
                "VALUES ('f', '[0,0,0,1]')"
            },
        )
        assert status == 403
        assert body["success"] is False
    finally:
        api.stop()
        db.close()


def test_d1_uses_sqlite_dialect_independently_of_v1_query(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db), dialect="postgres")
    api = HttpApiServer(db, engine=engine)
    api.start()
    try:
        assert call(api, "POST", "/v1/query", {"sql": "PRAGMA table_info(documents)"})[0] == 400
        status, body = call(
            api, "POST", "/query", {"sql": "PRAGMA table_info(documents)"}
        )
        assert status == 200
        assert body["success"] is True
    finally:
        api.stop()
        db.close()


def test_d1_aliases_and_health(server):
    api, _ = server
    status, body = call(api, "GET", "/health")
    assert status == 200
    assert body["d1"] == {
        "enabled": True,
        "dialect": "sqlite",
        "endpoints": ["/query", "/execute"],
    }
    status, body = call(api, "POST", "/d1/query", {"sql": "SELECT 1 AS one"})
    assert status == 200
    assert body["result"][0]["results"] == [{"one": 1}]
    status, body = call(
        api, "POST", "/v1/d1/execute", {"sql": "SELECT 2 AS two"}
    )
    assert status == 200
    assert body["result"][0]["results"] == [{"two": 2}]


def test_d1_multi_table_foreign_keys(server):
    api, _ = server
    for sql in (
        "CREATE TABLE parents (id TEXT PRIMARY KEY, name TEXT)",
        "CREATE TABLE children ("
        "id TEXT PRIMARY KEY, "
        "parent TEXT REFERENCES parents(id) ON DELETE CASCADE, "
        "name TEXT)",
    ):
        status, body = call(api, "POST", "/execute", {"sql": sql})
        assert status == 200
        assert body["success"] is True
        assert body["result"][0]["meta"]["changed_db"] is True

    status, body = call(
        api, "POST", "/execute", {"sql": "PRAGMA foreign_keys = ON"}
    )
    assert status == 200
    assert body["result"][0]["meta"]["changed_db"] is True
    status, body = call(
        api, "POST", "/query", {"sql": "PRAGMA foreign_keys"}
    )
    assert body["result"][0]["results"] == [{"foreign_keys": 1}]

    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "INSERT INTO parents (id, name) VALUES ('p', 'P')"},
    )
    assert status == 200
    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "INSERT INTO children (id, parent, name) VALUES ('c', 'p', 'C')"},
    )
    assert status == 200

    status, body = call(
        api,
        "POST",
        "/execute",
        {"sql": "INSERT INTO children (id, parent, name) VALUES ('x', 'missing', 'X')"},
    )
    assert status == 400
    assert body["success"] is False
    assert body["errors"][0]["code"] == "23503"

    status, body = call(
        api,
        "POST",
        "/execute",
        [
            {
                "sql": "INSERT INTO children (id, parent, name) "
                "VALUES ('d', 'p', 'D')"
            },
            {
                "sql": "INSERT INTO children (id, parent, name) "
                "VALUES ('y', 'missing', 'Y')"
            },
        ],
    )
    assert status == 400
    assert body["success"] is False
    assert body["errors"][0]["code"] == "23503"
    status, body = call(
        api, "POST", "/query", {"sql": "SELECT id FROM children ORDER BY id"}
    )
    assert body["result"][0]["results"] == [{"id": "c"}]

    status, body = call(
        api, "POST", "/execute", {"sql": "DELETE FROM parents WHERE id = 'p'"}
    )
    assert status == 200
    assert body["result"][0]["meta"]["changes"] == 1
    status, body = call(
        api, "POST", "/query", {"sql": "SELECT id FROM children"}
    )
    assert body["result"][0]["results"] == []
    status, body = call(
        api, "POST", "/query", {"sql": "PRAGMA foreign_key_check"}
    )
    assert body["result"][0]["results"] == []


def test_d1_http_receipt():
    from experiments.sqlite_http_receipt import run

    receipt = run()
    assert receipt["format"] == "mycelium-sqlite-http@1"
    assert receipt["failed"] == 0
    assert receipt["passed"] == len(receipt["checks"]) == 16


def test_d1_rejects_attach_database(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/query",
        {"sql": "ATTACH DATABASE 'other.npz' AS other"},
    )
    assert status == 400
    assert body["success"] is False
    assert "not supported" in body["errors"][0]["message"]


def test_d1_pragma_setter_is_a_write(server):
    api, _ = server
    status, body = call(
        api, "POST", "/execute", {"sql": "PRAGMA user_version = 7"}
    )
    assert status == 200
    page = body["result"][0]
    assert page["results"] == []
    assert page["meta"]["changed_db"] is True

    status, body = call(
        api, "POST", "/query", {"sql": "PRAGMA user_version"}
    )
    assert status == 200
    assert body["result"][0]["results"] == [{"user_version": 7}]

    status, body = call(
        api,
        "POST",
        "/execute",
        [{"sql": "PRAGMA user_version = 8"}],
    )
    assert status == 400
    assert body["errors"][0]["code"] == "0A000"
    status, body = call(
        api, "POST", "/query", {"sql": "PRAGMA user_version"}
    )
    assert body["result"][0]["results"] == [{"user_version": 7}]
