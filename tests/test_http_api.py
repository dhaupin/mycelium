import json
import socket
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium_ext.connectors.http_api_server import _jsonable
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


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


def make_e8_db(tmp_path):
    path = tmp_path / "http-e8.npz"
    if not path.exists():
        db = MyceliumDB.open(
            path,
            dim=8,
            index="e8ivf",
            compact=True,
            nlist=2,
            nprobe=1,
            candidates=4,
            auto_flush=False,
            log=False,
            fsync=False,
            persist_index=False,
        )
        rng = np.random.default_rng(5)
        db.put_many([f"e{index}" for index in range(30)], rng.normal(size=(30, 8)))
        db.flush()
        db.close()
    return MyceliumDB.open(path, readonly=True)


def calibration_receipt():
    return {
        "schema": "mycelium-search-perf@1",
        "index": "e8ivf",
        "corpus": {"name": "http", "dim": 8, "count": 30},
        "rows": [
            {
                "plan": {"kind": "fixed", "nprobe": 1, "candidates": 4},
                "recall_at_10": 0.9,
                "p50_ms": 0.1,
                "p99_ms": 0.2,
                "qps": 1000,
            }
        ],
    }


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


def test_stop_before_start_closes_without_waiting(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    try:
        api.stop()
        api.stop()
    finally:
        db.close()


def test_query_errors_report_a_sqlstate(server):
    api, _ = server
    status, body = call(api, "POST", "/v1/query", {"sql": "SELEC 1"})
    assert status == 400
    assert body["error"]["code"] == "42601"

    status, body = call(api, "POST", "/v1/query", {"sql": "SELECT * FROM missing"})
    assert status == 400
    assert body["error"]["code"] == "42P01"

    status, body = call(api, "POST", "/v1/query", {"sql": "SELECT 1/0"})
    assert status == 400
    assert body["error"]["code"] == "22012"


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
    original = db._search_with_budget_refs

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

    db._search_with_budget_refs = wrapped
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

        status, _ = call(api, "GET", "/health")
        assert status == 200
    finally:
        api.stop()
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
    status, health = call(api, "GET", "/health")
    assert status == 200
    assert health["index"]["name"] == "flat"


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
        status, body = call(
            api, "POST", "/v1/query", {"sql": "DELETE FROM documents WHERE id = 'a'"}
        )
        assert status == 403
        assert body["error"]["code"] == "42501"
        assert call(api, "POST", "/v1/query", {"sql": "SELECT 1", "params": "bad"})[0] == 400
        assert call(api, "POST", "/v1/query", {"sql": "SELECT 1", "max_rows": -1})[0] == 400
        assert call(api, "POST", "/v1/query", {"sql": "BEGIN"})[0] == 400
        assert call(api, "POST", "/v1/query", {"sql": "SAVEPOINT s"})[0] == 400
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
        status, body = call(
            api,
            "POST",
            "/v1/query",
            {"sql": "DELETE FROM documents WHERE id = 'a'"},
            token="reader",
        )
        assert status == 403
        assert body["error"]["code"] == "42501"
        status, body = call(
            api,
            "POST",
            "/v1/query",
            {"sql": "UPDATE documents SET title = 'alpha' WHERE id = 'a'"},
            token="writer",
        )
        assert status == 200
        assert body["tag"] == "UPDATE 1"
        status, body = call(
            api,
            "POST",
            "/v1/query",
            {
                "sql": "UPDATE documents SET title = 'alpha2' "
                "WHERE id = 'a' RETURNING id, title"
            },
            token="writer",
        )
        assert status == 200
        assert body["tag"] == "UPDATE 1"
        assert [column["name"] for column in body["columns"]] == ["id", "title"]
        assert body["rows"] == [["a", "alpha2"]]
    finally:
        api.stop()
        db.close()


def test_query_uses_configured_dialect(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db), dialect="mysql")
    api = HttpApiServer(db, engine=engine)
    api.start()
    try:
        status, body = call(
            api,
            "POST",
            "/v1/query",
            {"sql": "SELECT `id` FROM `documents` ORDER BY `id` LIMIT 1, 1"},
        )
        assert status == 200
        assert body["rows"] == [["b"]]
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
    assert "mycelium_http_connections_total" in text
    assert "mycelium_http_connections_active" in text
    assert "mycelium_http_requests_total" in text
    assert "mycelium_http_requests_in_flight" in text
    assert "mycelium_http_admission_queue_depth 0" in text
    assert "mycelium_http_admission_rejections_total" in text
    assert "mycelium_http_request_duration_seconds_count" in text
    assert "mycelium_http_responses_total{status=\"200\"}" in text


def test_request_body_timeout_returns_408(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, request_timeout=0.1)
    api.start()
    try:
        with socket.create_connection((api.host, api.port), timeout=2) as sock:
            sock.sendall(
                b"POST /v1/query HTTP/1.1\r\n"
                b"Host: localhost\r\n"
                b"Content-Type: application/json\r\n"
                b"Content-Length: 20\r\n\r\n{"
            )
            sock.settimeout(2)
            chunks = []
            while True:
                chunk = sock.recv(4096)
                if not chunk:
                    break
                chunks.append(chunk)
        response = b"".join(chunks)
        assert response.split(b"\r\n", 1)[0].endswith(b" 408 Request Timeout")
        assert b'"code":"57014"' in response
    finally:
        api.stop()
        db.close()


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

        status, body = _raw_call(
            api,
            "POST",
            "/v1/query",
            {"Transfer-Encoding": "chunked"},
        )
        assert status == 400
        assert "chunked" in body["error"]["message"]
    finally:
        api.stop()
        db.close()


def test_non_ascii_authorization_is_rejected_without_a_crash(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db, token="secret")
    api.start()
    try:
        status, body = _raw_call(
            api, "GET", "/health", {"Authorization": "Bearer \u00e9"}
        )
        assert status == 401
        assert body["error"]["code"] == "401"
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
        with pytest.raises(ValueError):
            HttpApiServer(db, request_timeout=0)
        with pytest.raises(ValueError):
            HttpApiServer(db, request_timeout=True)
        with pytest.raises(ValueError):
            HttpApiServer(db, request_timeout=float("nan"))
        with pytest.raises(ValueError):
            HttpApiServer(db, worker_id=-1)
    finally:
        db.close()


def test_server_calibration_plans_budgeted_and_unbudgeted_searches(tmp_path):
    db = make_e8_db(tmp_path)
    api = HttpApiServer(db, calibration=calibration_receipt())
    api.start()
    try:
        status, health = call(api, "GET", "/health")
        assert status == 200
        assert health["calibration"] == {
            "index": "e8ivf",
            "dim": 8,
            "lane": None,
            "rows": 1,
        }

        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {
                "vector": [0.1] * 8,
                "k": 3,
                "budget": {"recall_target": 0.5},
            },
        )
        assert status == 200
        assert body["explain"]["nprobe"] == 1
        assert body["explain"]["candidates"] == 4
        assert body["explain"]["estimated_recall"] == 0.9
        assert body["explain"]["recall_target_met"] is True

        status, body = call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {"vector": [0.1] * 8, "k": 3},
        )
        assert status == 200
        assert body["explain"]["estimated_recall"] == 0.9
        assert body["explain"]["fallback"] is None
    finally:
        api.stop()
        db.close()


def test_server_calibration_rejects_an_index_mismatch(tmp_path):
    db = make_db(tmp_path)
    try:
        with pytest.raises(ValueError, match="index"):
            HttpApiServer(db, calibration=calibration_receipt())
    finally:
        db.close()


def test_search_batch_returns_one_result_list_per_vector(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/v1/collections/documents/search-batch",
        {"vectors": [[1, 0, 0, 0], [0, 1, 0, 0]], "k": 1},
    )
    assert status == 200
    assert [row[0]["key"] for row in body["results"]] == ["a", "b"]
    status, body = call(
        api,
        "POST",
        "/v1/collections/documents/search-batch",
        {"vectors": []},
    )
    assert status == 400


def test_query_defaults_to_the_row_cap(server, monkeypatch):
    api, _ = server
    seen = {}
    original = api.engine.execute

    def wrapped(sql, params=None, max_rows=None):
        seen["max_rows"] = max_rows
        return original(sql, params, max_rows)

    monkeypatch.setattr(api.engine, "execute", wrapped)
    assert call(api, "POST", "/v1/query", {"sql": "SELECT 1"})[0] == 200
    assert seen["max_rows"] == 1000
    assert call(
        api, "POST", "/v1/query", {"sql": "SELECT 1", "max_rows": None}
    )[0] == 200
    assert seen["max_rows"] == 1000


def test_jsonable_turns_non_finite_numpy_values_into_null():
    assert _jsonable(np.array([np.nan, np.inf])) == [None, None]
    assert _jsonable({"value": np.float32(np.nan)}) == {"value": None}
    assert _jsonable((np.float32(np.nan), {"x": (np.inf,)})) == [
        None,
        {"x": [None]},
    ]


def test_http_query_rejects_deeply_nested_json(server):
    api, _ = server
    raw = ('{"x":' + "[" * 100_000 + "]" * 100_000 + "}").encode()
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}/v1/query",
        data=raw,
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with pytest.raises(urllib.error.HTTPError) as caught:
        urllib.request.urlopen(request)
    assert caught.value.code == 400
    body = json.loads(caught.value.read())
    assert "nesting" in body["error"]["message"]


def test_http_query_rejects_attach_database(server):
    api, _ = server
    status, body = call(
        api,
        "POST",
        "/v1/query",
        {"sql": "ATTACH DATABASE 'other.npz' AS other"},
    )
    assert status == 400
    assert "not supported" in body["error"]["message"]


def test_http_query_pragma_setter_is_a_write(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    api = HttpApiServer(db, engine=engine)
    api.start()
    try:
        status, body = call(
            api, "POST", "/v1/query", {"sql": "PRAGMA user_version = 7"}
        )
        assert status == 200
        assert body["rows"] == []

        status, body = call(
            api, "POST", "/v1/query", {"sql": "PRAGMA user_version"}
        )
        assert status == 200
        assert body["rows"] == [[7]]
    finally:
        api.stop()
        db.close()


def test_rejected_write_drains_its_body_before_closing(tmp_path):
    """A 403 must reach the caller even when the body was never parsed.

    Closing with unread received bytes sends an RST, so a Windows client sees
    `WinError 10053` instead of the rejection. The body is large enough that it
    cannot sit in the socket buffers, which makes the drain observable.
    """
    db = make_db(tmp_path)
    api = HttpApiServer(db, api_keys={"reader": "read"})
    api.start()
    try:
        body = b'{"operations": [' + b" " * (512 * 1024) + b"]}"
        head = (
            b"POST /v1/collections/documents/transaction HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Authorization: Bearer reader\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", api.port), timeout=30) as sock:
            # A send buffer this small means the body only fits if the server
            # keeps reading it after the rejection.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024)
            sock.sendall(head)
            sock.sendall(body)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        reply = b"".join(chunks)
        assert reply.split(b"\r\n", 1)[0].endswith(b" 403 Forbidden")
        assert b'"42501"' in reply
    finally:
        api.stop()
        db.close()


def test_unknown_method_with_a_body_is_drained(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        body = b"x" * (256 * 1024)
        head = (
            b"PATCH /v1/collections/documents/records/a HTTP/1.1\r\n"
            b"Host: 127.0.0.1\r\n"
            b"Content-Length: " + str(len(body)).encode("ascii") + b"\r\n\r\n"
        )
        with socket.create_connection(("127.0.0.1", api.port), timeout=30) as sock:
            # A send buffer this small means the body only fits if the server
            # keeps reading it after the rejection.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 16 * 1024)
            sock.sendall(head)
            sock.sendall(body)
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        reply = b"".join(chunks)
        assert reply.split(b"\r\n", 1)[0].endswith(b" 405 Method Not Allowed")
    finally:
        api.stop()
        db.close()
