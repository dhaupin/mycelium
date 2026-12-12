import json
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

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


def _instrument_search(db):
    state = {"active": 0, "max_active": 0, "lock": threading.Lock()}
    original = db.search_with_budget

    def wrapped(*args, **kwargs):
        with state["lock"]:
            state["active"] += 1
            state["max_active"] = max(state["max_active"], state["active"])
        try:
            time.sleep(0.05)
            return original(*args, **kwargs)
        finally:
            with state["lock"]:
                state["active"] -= 1

    db.search_with_budget = wrapped
    return state


def _two_searches(api):
    def one(_):
        return call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {"vector": [1, 0, 0, 0], "k": 2},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        return list(pool.map(one, range(2)))


def test_readonly_searches_run_concurrently(tmp_path):
    db = make_db(tmp_path, readonly=True)
    state = _instrument_search(db)
    api = HttpApiServer(db)
    api.start()
    try:
        assert all(status == 200 for status, _ in _two_searches(api))
        status, health = call(api, "GET", "/health")
        assert status == 200
        assert health["concurrent_reads"] is True
    finally:
        api.stop()
        db.close()
    assert state["max_active"] == 2


def test_writable_searches_stay_serialized(tmp_path):
    db = make_db(tmp_path)
    state = _instrument_search(db)
    api = HttpApiServer(db)
    api.start()
    try:
        assert all(status == 200 for status, _ in _two_searches(api))
        status, health = call(api, "GET", "/health")
        assert status == 200
        assert health["concurrent_reads"] is False
    finally:
        api.stop()
        db.close()
    assert state["max_active"] == 1


def test_max_concurrent_health_and_503(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, max_concurrent=1)
    api.start()
    try:
        status, body = call(api, "GET", "/health")
        assert status == 200
        assert body["max_concurrent"] == 1

        api.semaphore.acquire()
        try:
            request = urllib.request.Request(
                f"http://127.0.0.1:{api.port}/health", method="GET"
            )
            with pytest.raises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(request)
            assert error.value.code == 503
            payload = json.loads(error.value.read())
            assert payload["error"]["code"] == "53300"
            assert error.value.headers["Retry-After"] == "1"
        finally:
            api.semaphore.release()

        status, body = call(api, "GET", "/health")
        assert status == 200
        assert body["service"]["rejected_total"] == 1
    finally:
        api.stop()
        db.close()


def test_service_metrics_in_health_and_prometheus(server):
    api, _ = server
    status, body = call(api, "GET", "/health")
    assert status == 200
    assert body["request_timeout_s"] is None
    assert body["service"]["requests_total"] >= 1
    assert "responses" in body["service"]

    request = urllib.request.Request(f"http://127.0.0.1:{api.port}/v1/metrics")
    with urllib.request.urlopen(request) as response:
        text = response.read().decode("utf-8")
    assert "mycelium_http_requests_total" in text
    assert "mycelium_http_active_requests" in text
    assert "mycelium_http_rejected_total" in text
    assert "mycelium_http_responses_total{status=\"200\"}" in text


def test_request_timeout_closes_an_idle_connection(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, request_timeout=0.2)
    api.start()
    try:
        with socket.create_connection((api.host, api.port), timeout=2) as sock:
            sock.settimeout(2)
            assert sock.recv(1) == b""
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if api.metrics_snapshot()["timeouts_total"] >= 1:
                break
            time.sleep(0.02)
        assert api.metrics_snapshot()["timeouts_total"] >= 1
    finally:
        api.stop()
        db.close()


def test_request_timeout_must_be_positive(tmp_path):
    db = make_db(tmp_path)
    try:
        with pytest.raises(ValueError, match="request_timeout"):
            HttpApiServer(db, request_timeout=0)
        with pytest.raises(ValueError, match="request_timeout"):
            HttpApiServer(db, request_timeout=True)
    finally:
        db.close()


def test_auth_precedes_admission(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, token="secret", max_concurrent=1)
    api.start()
    try:
        api.semaphore.acquire()
        try:
            status, body = call(api, "GET", "/health")
            assert status == 401
            assert body["error"]["code"] == "401"
        finally:
            api.semaphore.release()
        status, _ = call(api, "GET", "/health", token="secret")
        assert status == 200
    finally:
        api.stop()
        db.close()


def test_max_concurrent_must_be_positive(tmp_path):
    db = make_db(tmp_path)
    try:
        with pytest.raises(ValueError, match="max_concurrent"):
            HttpApiServer(db, max_concurrent=0)
    finally:
        db.close()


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


def _raw_call(api, method, path, headers, body=b""):
    import http.client

    connection = http.client.HTTPConnection(api.host, api.port, timeout=5)
    try:
        connection.putrequest(method, path)
        for name, value in headers.items():
            connection.putheader(name, value)
        connection.endheaders()
        if body:
            connection.send(body)
        response = connection.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw else None
    finally:
        connection.close()


def test_bad_content_length_and_oversized_body(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, max_body=32)
    api.start()
    try:
        status, body = _raw_call(
            api,
            "POST",
            "/v1/query",
            {"Content-Length": "-1"},
        )
        assert status == 400
        assert "non-negative" in body["error"]["message"]

        status, body = _raw_call(
            api,
            "POST",
            "/v1/query",
            {"Content-Length": "abc"},
        )
        assert status == 400
        assert "integer" in body["error"]["message"]

        status, body = _raw_call(
            api,
            "POST",
            "/v1/query",
            {"Content-Length": "64"},
        )
        assert status == 400
        assert "too large" in body["error"]["message"]
    finally:
        api.stop()
        db.close()


def test_transaction_limits_and_scopes(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        operations = [
            {"op": "put", "key": f"bulk{index}", "vector": [1, 0, 0, 0]}
            for index in range(1001)
        ]
        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/transaction",
            {"operations": operations},
        )
        assert status == 400
        assert "at most" in body["error"]["message"]
    finally:
        api.stop()
        db.close()

    db = make_db(tmp_path, readonly=True)
    api = HttpApiServer(db)
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/transaction",
            {"operations": [{"op": "delete", "key": "a"}]},
        )
        assert status == 403
        assert body["error"]["code"] == "42501"
    finally:
        api.stop()
        db.close()

    db = make_db(tmp_path)
    api = HttpApiServer(db, api_keys={"reader": "read", "writer": "write"})
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/transaction",
            {"operations": [{"op": "delete", "key": "a"}]},
            token="reader",
        )
        assert status == 403
        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/transaction",
            {"operations": [{"op": "delete", "key": "a"}]},
            token="writer",
        )
        assert status == 200
        assert body["deleted"] == 1
    finally:
        api.stop()
        db.close()


def test_query_search_and_scan_limits(server):
    api, _ = server
    assert call(
        api,
        "POST",
        "/v1/query",
        {"sql": "SELECT 1", "max_rows": 1001},
    )[0] == 400
    assert call(
        api,
        "POST",
        "/v1/collections/documents/search",
        {"vector": [1, 0, 0, 0], "k": 0},
    )[0] == 400
    assert call(
        api,
        "POST",
        "/v1/collections/documents/search",
        {"vector": [1, 0, 0, 0], "k": 1001},
    )[0] == 400
    assert call(api, "GET", "/v1/collections/documents/records?limit=0")[0] == 400
    assert call(api, "GET", "/v1/collections/documents/records?limit=1001")[0] == 400
    assert call(api, "GET", "/v1/collections/documents/records?limit=abc")[0] == 400
    assert call(
        api,
        "GET",
        "/v1/collections/documents/records?vectors=maybe",
    )[0] == 400


def test_constructor_rejects_bad_limits(tmp_path):
    db = make_db(tmp_path)
    try:
        with pytest.raises(ValueError):
            HttpApiServer(db, max_body=-1)
        with pytest.raises(ValueError):
            HttpApiServer(db, max_body=True)
        with pytest.raises(ValueError):
            HttpApiServer(db, api_keys={"key": "owner"})
    finally:
        db.close()
