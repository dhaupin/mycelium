"""0.4.0 extension isolation, /srv hardening, and lazy loading."""

from __future__ import annotations

import json
import math
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters import (
    ADAPTERS,
    Adapter,
    get_adapter,
    register_adapter,
)
from mycelium_ext.connectors import (
    CONNECTORS,
    Connector,
    ConnectorSpec,
    connector_matrix,
    register_connector,
)
from mycelium_ext.connectors.http_api import HttpApiServer
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.srv import SrvError, SrvFunction, SrvRegistry
from mycelium_ext.validation import json_safe

ROOT = Path(__file__).resolve().parent.parent


def _call(api, method, path, body=None):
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


def _multi_table(tmp_path):
    path = tmp_path / "collections.npz"
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    engine.execute(
        "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB, title TEXT, n INTEGER)"
    )
    engine.execute(
        "CREATE TABLE notes (id TEXT PRIMARY KEY, embedding BLOB, title TEXT, n INTEGER)"
    )
    engine.execute(
        "INSERT INTO documents (id, embedding, title, n) "
        "VALUES ('d', '[1,0,0,0]', 'doc', 1)"
    )
    engine.execute(
        "INSERT INTO notes (id, embedding, title, n) "
        "VALUES ('n', '[1,0,0,0]', 'note', 2)"
    )
    api = HttpApiServer(db, engine=engine)
    api.start()
    return api, db, engine


def test_http_collection_routes_are_scope_isolated(tmp_path):
    api, db, engine = _multi_table(tmp_path)
    try:
        status, docs = _call(api, "GET", "/v1/collections/documents/records")
        assert status == 200
        assert [item["key"] for item in docs["records"]] == ["d"]
        assert all("\x1f" not in item["key"] for item in docs["records"])

        status, notes = _call(api, "GET", "/v1/collections/notes/records")
        assert status == 200
        assert [item["key"] for item in notes["records"]] == ["n"]

        assert _call(api, "GET", "/v1/collections/notes/records/n")[0] == 200
        assert _call(api, "GET", "/v1/collections/documents/records/n")[0] == 404
        assert (
            _call(api, "GET", "/v1/collections/documents/records/notes%1Fn")[0]
            == 400
        )

        status, body = _call(
            api,
            "PUT",
            "/v1/collections/notes/records/x",
            {"vector": [0, 1, 0, 0], "payload": {"title": "x"}},
        )
        assert status == 200 and body["written"] is True
        assert db.get("notes\x1fx")[1] == {"title": "x"}
        assert _call(api, "GET", "/v1/collections/notes/records/x")[0] == 200
        assert _call(api, "GET", "/v1/collections/documents/records/x")[0] == 404

        status, body = _call(
            api,
            "POST",
            "/v1/collections/notes/records",
            {
                "records": [
                    {"key": "y", "vector": [0, 0, 1, 0], "payload": {"title": "y"}}
                ]
            },
        )
        assert status == 200 and body["written"] == 1
        assert db.get("notes\x1fy")[1] == {"title": "y"}

        status, body = _call(
            api,
            "POST",
            "/v1/collections/notes/transaction",
            {
                "operations": [
                    {"op": "put", "key": "z", "vector": [0, 0, 0, 1]},
                    {"op": "delete", "key": "n"},
                ]
            },
        )
        assert status == 200
        assert body == {"written": 1, "deleted": 1, "count": 3}
        assert "notes\x1fn" not in db
        assert "d" in db

        status, docs_stats = _call(
            api, "GET", "/v1/collections/documents/stats"
        )
        status, notes_stats = _call(api, "GET", "/v1/collections/notes/stats")
        assert status == 200
        assert docs_stats["count"] == 1
        assert notes_stats["count"] == 3

        status, body = _call(
            api,
            "DELETE",
            "/v1/collections/notes/records/x",
        )
        assert status == 200 and body["deleted"] is True
        assert "notes\x1fx" not in db
        assert "d" in db

        # SQL still sees the same underlying table-prefixed rows.
        assert engine.execute("SELECT id FROM notes ORDER BY id").rows == (
            ("y",),
            ("z",),
        )
    finally:
        api.stop()
        db.close()


def test_http_collection_search_and_batch_do_not_leak_across_tables(tmp_path):
    api, db, _ = _multi_table(tmp_path)
    try:
        status, docs = _call(
            api,
            "POST",
            "/v1/collections/documents/search",
            {"vector": [1, 0, 0, 0], "k": 10},
        )
        assert status == 200
        assert [match["key"] for match in docs["matches"]] == ["d"]
        assert docs["explain"]["fallback"] == "collection_scan"

        status, notes = _call(
            api,
            "POST",
            "/v1/collections/notes/search",
            {"vector": [1, 0, 0, 0], "k": 10, "where": {"n": 2}},
        )
        assert status == 200
        assert [match["key"] for match in notes["matches"]] == ["n"]

        status, empty = _call(
            api,
            "POST",
            "/v1/collections/notes/search",
            {"vector": [1, 0, 0, 0], "k": 10, "where": {"n": 99}},
        )
        assert status == 200 and empty["matches"] == []

        status, batch = _call(
            api,
            "POST",
            "/v1/collections/notes/search-batch",
            {"vectors": [[1, 0, 0, 0], [0, 1, 0, 0]], "k": 5},
        )
        assert status == 200
        assert [row[0]["key"] for row in batch["results"]] == ["n", "n"]

        # Filtered pagination uses display keys and stays inside notes.
        status, page = _call(
            api, "GET", "/v1/collections/notes/records?prefix=n&limit=1"
        )
        assert status == 200
        assert [item["key"] for item in page["records"]] == ["n"]
        assert page["has_more"] is False
        assert all("\x1f" not in item["key"] for item in page["records"])
    finally:
        api.stop()
        db.close()


def test_json_safe_rejects_bad_values_and_bounds():
    json_safe({"a": [1, 2.5, "x", True, None]})
    for bad in (
        {"x": float("nan")},
        {"x": float("inf")},
        {1: "non-string key"},
        object(),
    ):
        with pytest.raises(ValueError):
            json_safe(bad)
    cyclic = {}
    cyclic["self"] = cyclic
    with pytest.raises(ValueError, match="circular"):
        json_safe(cyclic)
    deep = []
    cursor = deep
    for _ in range(80):
        child = []
        cursor.append(child)
        cursor = child
    with pytest.raises(ValueError, match="nested"):
        json_safe(deep)
    with pytest.raises(ValueError, match="too long"):
        json_safe("abcdef", max_string=5)
    with pytest.raises(ValueError, match="too many"):
        json_safe([1, 2, 3], max_nodes=2)


def test_srv_validation_covers_args_results_and_schema_constraints():
    with pytest.raises(ValueError):
        json_safe({"x": math.nan})

    registry = SrvRegistry()
    registry.register(
        SrvFunction(
            "text",
            "Constrained text.",
            lambda args: args["value"],
            {
                "type": "object",
                "required": ["value"],
                "properties": {
                    "value": {
                        "type": "string",
                        "minLength": 2,
                        "maxLength": 4,
                        "pattern": "^[a-z]+$",
                    }
                },
            },
        )
    )
    registry.register(
        SrvFunction(
            "items",
            "Constrained items.",
            lambda args: len(args["items"]),
            {
                "type": "object",
                "required": ["items"],
                "properties": {
                    "items": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 2,
                        "items": {"type": "integer"},
                    }
                },
            },
        )
    )
    assert registry.call("text", {"value": "abc"}) == "abc"
    assert registry.call("items", {"items": [1, 2]}) == 2
    for value in ("a", "abcde", "ABC"):
        with pytest.raises(SrvError) as error:
            registry.call("text", {"value": value})
        assert (error.value.code, error.value.status) == ("EFI_BAD_ARGUMENT", 400)
    for items in ([], [1, 2, 3], ["x"]):
        with pytest.raises(SrvError) as error:
            registry.call("items", {"items": items})
        assert error.value.code == "EFI_BAD_ARGUMENT"

    bad_results = SrvRegistry()
    deep_result = []
    cursor = deep_result
    for _ in range(70):
        child = []
        cursor.append(child)
        cursor = child
    for name, result in (
        ("nan", {"value": float("nan")}),
        ("inf", {"value": float("inf")}),
        ("deep", {"value": deep_result}),
    ):
        bad_results.register(
            SrvFunction(name, "bad output", lambda args, result=result: result)
        )
        with pytest.raises(SrvError) as error:
            bad_results.call(name, {})
        assert (error.value.code, error.value.status) == ("EFI_BAD_OUTPUT", 500)

    cyclic_result = {}
    cyclic_result["self"] = cyclic_result
    bad_results.register(
        SrvFunction("cycle", "cyclic output", lambda args: cyclic_result)
    )
    with pytest.raises(SrvError) as error:
        bad_results.call("cycle", {})
    assert error.value.code == "EFI_BAD_OUTPUT"

    bad_args = SrvRegistry()
    bad_args.register(SrvFunction("echo", "echo", lambda args: args))
    with pytest.raises(SrvError) as error:
        bad_args.call("echo", {"x": float("nan")})
    assert error.value.code == "EFI_BAD_ARGUMENT"
    with pytest.raises(SrvError) as error:
        bad_args.call("echo", {"x": cyclic_result})
    assert error.value.code == "EFI_BAD_ARGUMENT"

    malformed = SrvRegistry()
    malformed.register(
        SrvFunction(
            "bad_pattern",
            "bad pattern",
            lambda args: args.get("value"),
            {"type": "object", "properties": {"value": {"pattern": "["}}},
        )
    )
    with pytest.raises(SrvError) as error:
        malformed.call("bad_pattern", {"value": "x"})
    assert (error.value.code, error.value.status) == ("EFI_BAD_SCHEMA", 500)


def test_extension_imports_are_lazy():
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, mycelium_ext; "
                "assert 'mycelium_ext.adapters' not in sys.modules; "
                "assert 'mycelium_ext.connectors' not in sys.modules; "
                "assert 'mycelium_ext.srv' not in sys.modules; "
                "from mycelium_ext import ADAPTERS, CONNECTORS; "
                "assert sorted(ADAPTERS); assert sorted(CONNECTORS)"
            ),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_adapter_aliases_and_connector_capabilities_are_in_process_only():
    demo = Adapter("demo.json", 1, "demo", {"stream": True}, {"format": "json"})
    alias = "demo_json_test_alias"
    register_adapter(demo, aliases=[alias])
    try:
        assert get_adapter(alias) is demo
        assert get_adapter("demo.json") is demo
        other = Adapter("other.json", 1, "other", {}, {})
        with pytest.raises(ValueError, match="alias"):
            register_adapter(other, aliases=[alias])
        with pytest.raises(ValueError, match="alias"):
            register_adapter(other, aliases=["demo.json"])
    finally:
        ADAPTERS.pop("demo.json", None)
        from mycelium_ext import adapters as adapter_module

        adapter_module._ALIASES.pop(alias, None)

    spec = ConnectorSpec(
        "demo.tcp",
        1,
        "demo",
        "tcp",
        9999,
        "sql.postgres",
        "Demo connector",
        supported_adapters=("sql.postgres",),
        capabilities={"search_batch": True},
    )
    assert spec.describe()["supported_adapters"] == ["sql.postgres"]
    assert spec.describe()["capabilities"] == {"search_batch": True}

    class DemoConnector(Connector):
        pass

    demo_connector = DemoConnector()
    demo_connector.spec = spec
    with pytest.raises(ValueError, match="supported_adapters"):
        ConnectorSpec(
            "bad.tcp",
            1,
            "bad",
            "tcp",
            1,
            "sql.postgres",
            "Bad",
            supported_adapters=("sql.mysql",),
        )
    with pytest.raises(ValueError, match="capabilities"):
        ConnectorSpec(
            "bad.tcp",
            1,
            "bad",
            "tcp",
            1,
            None,
            "Bad",
            capabilities={"x": "yes"},
        )

    register_connector(demo_connector, aliases=["demo_tcp_alias"])
    try:
        rows = [
            row
            for row in connector_matrix()
            if row["connector"] == "demo.tcp"
        ]
        assert {row["adapter"]: row["status"] for row in rows} == {
            "sql.mysql": "not-supported",
            "sql.postgres": "supported",
            "sql.sqlite": "not-supported",
        }
        assert any(row["default"] for row in rows if row["adapter"] == "sql.postgres")
    finally:
        CONNECTORS.pop("demo.tcp", None)
        from mycelium_ext import connectors as connector_module

        connector_module._ALIASES.pop("demo_tcp_alias", None)
