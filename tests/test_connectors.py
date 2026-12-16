"""Engine adapters and connectors: registries, families, and sessions."""

from __future__ import annotations

import pytest

from mycelium_ext.adapters import (
    ADAPTERS,
    Adapter,
    adapter_families,
    adapter_for,
    get_adapter,
    register_adapter,
)
from mycelium_ext.adapters.sql import get_sql_adapter
from mycelium_ext.adapters.sql.sqlite.affinity import affinity_for
from mycelium_ext.connectors import (
    Binding,
    CONNECTORS,
    Connector,
    ConnectorSpec,
    Principal,
    SchemaBinding,
    Session,
    connector_families,
    connector_matrix,
    get_connector,
    register_connector,
)
from mycelium_ext.adapters.sql.dialect import POSTGRES, SQLITE


def test_adapter_registry_is_namespaced_and_aliasable():
    assert sorted(ADAPTERS) == ["sql.mysql", "sql.postgres", "sql.sqlite"]
    assert get_adapter("sql.postgres") is ADAPTERS["sql.postgres"]
    assert get_adapter("postgres") is ADAPTERS["sql.postgres"]
    assert get_adapter("postgresql") is ADAPTERS["sql.postgres"]
    assert get_adapter("mariadb") is ADAPTERS["sql.mysql"]
    assert get_adapter("sqlite3") is ADAPTERS["sql.sqlite"]
    assert get_adapter(SQLITE) is ADAPTERS["sql.sqlite"]
    assert adapter_for(POSTGRES) is ADAPTERS["sql.postgres"]
    assert get_sql_adapter("pg") is ADAPTERS["sql.postgres"]
    assert adapter_families() == ["sql"]


def test_adapter_rejects_unknown_name():
    with pytest.raises(ValueError, match="unknown adapter"):
        get_adapter("oracle")


def test_adapter_registry_accepts_a_new_family():
    demo = Adapter("demo.json", 1, "demo", {"stream": True}, {"format": "json"})
    register_adapter(demo)
    try:
        assert get_adapter("demo.json") is demo
        assert "demo" in adapter_families()
        assert demo.supports("stream")
        assert not demo.supports("missing")
        assert demo.describe() == {
            "id": "demo.json",
            "version": 1,
            "family": "demo",
            "capabilities": {"stream": True},
            "metadata": {"format": "json"},
        }
        with pytest.raises(ValueError, match="already registered"):
            register_adapter(demo)
    finally:
        ADAPTERS.pop("demo.json", None)


def test_sql_adapter_describe_keeps_the_dialect():
    described = ADAPTERS["sql.sqlite"].describe()
    assert described["id"] == "sql.sqlite"
    assert described["family"] == "sql"
    assert described["dialect"] == "sqlite"
    assert described["capabilities"]["type_affinity"] is True


def test_affinity_compatibility_path_matches_adapter():
    assert affinity_for("INTEGER") == "INTEGER"
    assert affinity_for("VARCHAR(20)") == "TEXT"


def test_connector_registry_is_namespaced_and_aliasable():
    assert sorted(CONNECTORS) == [
        "http.api",
        "sql.d1_http",
        "sql.embedded",
        "sql.mysql_wire",
        "sql.pgwire",
    ]
    assert get_connector("sql.pgwire") is CONNECTORS["sql.pgwire"]
    assert get_connector("pgwire") is CONNECTORS["sql.pgwire"]
    assert get_connector("postgres").id == "sql.pgwire"
    assert get_connector("mysql").id == "sql.mysql_wire"
    assert get_connector("d1").id == "sql.d1_http"
    assert get_connector("embedded").id == "sql.embedded"
    assert get_connector("local").id == "sql.embedded"
    assert get_connector("sqlite").id == "sql.embedded"
    assert get_connector("http").id == "http.api"
    assert get_connector("http_api").id == "http.api"
    assert connector_families() == ["http", "sql"]
    assert all(
        item.default_adapter is None or item.default_adapter in ADAPTERS
        for item in CONNECTORS.values()
    )


def test_connector_rejects_unknown_name():
    with pytest.raises(ValueError, match="unknown connector"):
        get_connector("oracle")


def test_connector_registry_accepts_a_new_family():
    class DemoConnector(Connector):
        spec = ConnectorSpec(
            "demo.tcp",
            1,
            "demo",
            "tcp",
            9999,
            "demo.json",
            "Demo connector",
        )

    demo = DemoConnector()
    register_connector(demo)
    try:
        assert get_connector("demo.tcp") is demo
        assert demo.family == "demo"
        assert demo.default_port == 9999
        assert demo.describe()["default_adapter"] == "demo.json"
        with pytest.raises(ValueError, match="already registered"):
            register_connector(demo)
    finally:
        CONNECTORS.pop("demo.tcp", None)


def test_principal_binding_and_session_description():
    read = Principal("reader", ("read",), "token")
    assert read.allows("read")
    assert not read.allows("write")
    assert Principal("admin", ("admin",)).allows("admin")
    with pytest.raises(ValueError):
        read.allows("owner")

    binding = SchemaBinding(
        "vectors.npz", "documents", "default", "id", "embedding"
    )
    session = Session("sql.pgwire", "sql.postgres", read, binding)
    described = session.describe()
    assert described["connector"] == "sql.pgwire"
    assert described["adapter"] == "sql.postgres"
    assert described["principal"]["roles"] == ["read"]
    assert described["binding"]["kind"] == "sql.table"
    assert described["binding"]["table"] == "documents"
    assert described["in_transaction"] is False

    generic = Binding("http.collection", "notes", {"dim": 4})
    assert generic.describe() == {
        "kind": "http.collection",
        "target": "notes",
        "options": {"dim": 4},
    }


def test_matrix_marks_only_declared_pairs_supported():
    pairs = connector_matrix()
    supported = {
        (pair["connector"], pair["adapter"])
        for pair in pairs
        if pair["status"] == "supported"
    }
    assert supported == {
        ("sql.pgwire", "sql.postgres"),
        ("sql.mysql_wire", "sql.mysql"),
        ("sql.d1_http", "sql.sqlite"),
        ("sql.embedded", "sql.sqlite"),
        ("http.api", "sql.postgres"),
        ("http.api", "sql.mysql"),
        ("http.api", "sql.sqlite"),
    }
    assert all(
        pair["status"] == "supported"
        for pair in pairs
        if pair["connector"] == "http.api"
    )
