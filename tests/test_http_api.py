import json
import urllib.error
import urllib.request

import pytest

from mycelium import HttpApiServer, MyceliumDB


def make_db(tmp_path, readonly=False):
    path = tmp_path / "http.npz"
    if not path.exists():
        db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
        db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
        db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
        db.close()
    return MyceliumDB.open(path, readonly=readonly)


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


def test_health_tables_and_query(server):
    api, _ = server
    status, body = call(api, "GET", "/health")
    assert status == 200
    assert body["count"] == 3
    assert body["dim"] == 4

    status, body = call(api, "GET", "/v1/tables")
    assert status == 200
    assert body["tables"][0]["name"] == "documents"

    status, body = call(
        api,
        "POST",
        "/v1/query",
        {
            "sql": "SELECT id, title FROM documents WHERE tenant = $1 ORDER BY id",
            "params": ["t1"],
        },
    )
    assert status == 200
    assert body["tag"] == "SELECT 2"
    assert body["rows"] == [["a", "alpha"], ["b", "beta"]]
    assert [column["name"] for column in body["columns"]] == ["id", "title"]


def test_explain_and_search(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/v1/query",
        {
            "sql": "EXPLAIN SELECT id FROM documents "
            "ORDER BY embedding <-> $1 LIMIT 2",
            "params": [[1, 0, 0, 0]],
        },
    )
    assert status == 200
    plan = json.loads(body["rows"][0][0])
    assert plan["strategy"] == "vector_search"

    status, body = call(
        api,
        "POST",
        "/v1/collections/documents/search",
        {
            "vector": [1, 0, 0, 0],
            "k": 2,
            "where": {"tenant": "t1"},
            "budget": {"max_candidates": 4},
        },
    )
    assert status == 200
    assert [match["key"] for match in body["matches"]] == ["a", "b"]
    assert body["explain"]["candidates"] == 2


def test_record_read_write_and_pagination(server):
    api, _ = server
    status, body = call(api, "GET", "/v1/collections/documents/records/a")
    assert status == 200
    assert body["key"] == "a"
    assert body["vector"] == [1.0, 0.0, 0.0, 0.0]

    status, body = call(
        api, "PUT", "/v1/collections/documents/records/d",
        {"vector": [0, 0, 0, 1], "payload": {"title": "delta"}},
    )
    assert status == 200
    status, body = call(
        api,
        "POST",
        "/v1/collections/documents/records",
        {
            "records": [
                {"key": "e", "vector": [0, 0, 0, 1], "payload": {"title": "epsilon"}}
            ]
        },
    )
    assert status == 200 and body["written"] == 1

    status, body = call(api, "GET", "/v1/collections/documents/records?limit=2&vectors=1")
    assert status == 200
    assert len(body["records"]) == 2
    assert body["has_more"] is True
    assert "vector" in body["records"][0]
    status, body = call(
        api, "GET", f"/v1/collections/documents/records?after={body['next_after']}"
    )
    assert status == 200
    assert body["records"][0]["key"] == "c"

    status, body = call(api, "DELETE", "/v1/collections/documents/records/e")
    assert status == 200
    assert call(api, "GET", "/v1/collections/documents/records/e")[0] == 404


def test_auth_read_only_and_errors(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, token="secret")
    api.start()
    try:
        assert call(api, "GET", "/health")[0] == 401
        assert call(api, "GET", "/health", token="secret")[0] == 200
        assert call(api, "GET", "/v1/collections/missing/records/a")[0] == 401
    finally:
        api.stop()
        db.close()

    db = make_db(tmp_path, readonly=True)
    api = HttpApiServer(db)
    api.start()
    try:
        status, body = call(
            api, "PUT", "/v1/collections/documents/records/a",
            {"vector": [1, 0, 0, 0]},
        )
        assert status == 403
        assert body["error"]["code"] == "42501"
        assert call(api, "POST", "/v1/query", {"sql": "SELECT 1"})[0] == 200
        assert call(api, "POST", "/v1/query", {"sql": "SELECT 1", "params": "bad"})[0] == 400
        assert call(api, "POST", "/v1/query", {"sql": "SELECT 1", "max_rows": -1})[0] == 400
        assert call(api, "GET", "/v1/collections/documents/records/a")[0] == 200
    finally:
        api.stop()
        db.close()


def test_cors_and_bad_json(server):
    api, _ = server
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}/health",
        method="OPTIONS",
        headers={"Origin": "https://example.test"},
    )
    response = urllib.request.urlopen(request)
    assert response.status == 204
    assert response.headers["Access-Control-Allow-Origin"] == "*"

    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}/v1/query",
        data=b"{not json",
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(request)
    assert caught.value.code == 400
    body = json.loads(caught.value.read())
    assert "invalid JSON" in body["error"]["message"]


def test_atomic_transaction_endpoint(server):
    api, db = server
    status, body = call(
        api,
        "POST",
        "/v1/collections/documents/transaction",
        {
            "operations": [
                {"op": "put", "key": "f", "vector": [0, 0, 0, 1], "payload": {"title": "f"}},
                {"op": "delete", "key": "a"},
            ]
        },
    )
    assert status == 200
    assert body == {"written": 1, "deleted": 1, "count": 3}
    assert call(api, "GET", "/v1/collections/documents/records/f")[0] == 200
    assert call(api, "GET", "/v1/collections/documents/records/a")[0] == 404
    assert call(
        api,
        "POST",
        "/v1/collections/documents/transaction",
        {"operations": [{"op": "nope", "key": "x"}]},
    )[0] == 400


def test_scoped_api_keys(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, api_keys={"reader": "read", "writer": "write"})
    api.start()
    try:
        assert call(api, "GET", "/health", token="reader")[1]["scope"] == "read"
        assert call(api, "GET", "/health", token="missing")[0] == 401
        status, body = call(
            api,
            "PUT",
            "/v1/collections/documents/records/d",
            {"vector": [0, 0, 0, 1], "payload": {"title": "delta"}},
            token="writer",
        )
        assert status == 200 and body["written"] is True
        status, body = call(
            api,
            "PUT",
            "/v1/collections/documents/records/e",
            {"vector": [1, 1, 0, 0]},
            token="reader",
        )
        assert status == 403
        assert body["error"]["code"] == "42501"
        assert call(api, "DELETE", "/v1/collections/documents/records/d", token="reader")[0] == 403
        assert call(api, "DELETE", "/v1/collections/documents/records/d", token="writer")[0] == 200
    finally:
        api.stop()
        db.close()


def test_stats_and_metrics(server):
    api, _ = server
    status, body = call(api, "GET", "/v1/collections/documents/stats")
    assert status == 200
    assert body["count"] == 3
    assert body["dim"] == 4

    request = urllib.request.Request(f"http://127.0.0.1:{api.port}/v1/metrics")
    with urllib.request.urlopen(request) as response:
        text = response.read().decode("utf-8")
    assert response.status == 200
    assert "mycelium_records 3" in text
    assert "mycelium_dim 4" in text
