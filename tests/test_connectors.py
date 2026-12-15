"""Adapters and connectors: registries, aliases, and session metadata."""

from __future__ import annotations

import pytest

from mycelium.sql.adapters import ADAPTERS, Adapter, adapter_for, get_adapter
from mycelium.sql.affinity import affinity_for
from mycelium.sql.connectors import (
    CONNECTORS,
    Principal,
    SchemaBinding,
    Session,
    connector_matrix,
    get_connector,
)
from mycelium.sql.dialect import POSTGRES, SQLITE


def test_adapter_registry_and_aliases():
    assert sorted(ADAPTERS) == ["mysql", "postgres", "sqlite"]
    assert get_adapter("postgresql") is ADAPTERS["postgres"]
    assert get_adapter("mariadb") is ADAPTERS["mysql"]
    assert get_adapter("sqlite3") is ADAPTERS["sqlite"]
    assert get_adapter(SQLITE) is ADAPTERS["sqlite"]
    assert adapter_for(POSTGRES) is ADAPTERS["postgres"]
    assert ADAPTERS["sqlite"].supports("type_affinity")
    assert not ADAPTERS["postgres"].supports("type_affinity")


def test_adapter_rejects_unknown_name():
    with pytest.raises(ValueError, match="unknown SQL adapter"):
        get_adapter("oracle")


def test_affinity_compatibility_path_matches_adapter():
    assert affinity_for("INTEGER") == "INTEGER"
    assert affinity_for("VARCHAR(20)") == "TEXT"


def test_connector_registry_and_aliases():
    assert sorted(CONNECTORS) == ["d1_http", "http_api", "mysql_wire", "pgwire"]
    assert get_connector("postgres").id == "pgwire"
    assert get_connector("mysql").id == "mysql_wire"
    assert get_connector("d1").id == "d1_http"
    assert get_connector("http").id == "http_api"
    assert get_connector("d1_http").default_adapter == "sqlite"
    assert all(item.default_adapter in ADAPTERS for item in CONNECTORS.values())


def test_connector_rejects_unknown_name():
    with pytest.raises(ValueError, match="unknown connector"):
        get_connector("oracle")


def test_principal_roles_and_session_description():
    read = Principal("reader", ("read",), "token")
    assert read.allows("read")
    assert not read.allows("write")
    assert Principal("admin", ("admin",)).allows("admin")
    with pytest.raises(ValueError):
        read.allows("owner")

    session = Session(
        connector="pgwire",
        adapter="postgres",
        principal=read,
        binding=SchemaBinding("vectors.npz", "documents", "default", "id", "embedding"),
    )
    described = session.describe()
    assert described["connector"] == "pgwire"
    assert described["adapter"] == "postgres"
    assert described["principal"]["roles"] == ["read"]
    assert described["binding"]["table"] == "documents"
    assert described["in_transaction"] is False


def test_matrix_marks_only_declared_pairs_supported():
    pairs = connector_matrix()
    supported = {
        (pair["connector"], pair["adapter"])
        for pair in pairs
        if pair["status"] == "supported"
    }
    assert supported == {
        ("pgwire", "postgres"),
        ("mysql_wire", "mysql"),
        ("d1_http", "sqlite"),
        ("http_api", "postgres"),
        ("http_api", "mysql"),
        ("http_api", "sqlite"),
    }
    assert all(
        pair["status"] == "supported"
        for pair in pairs
        if pair["connector"] == "http_api"
    )


def test_adapter_describe_is_json_safe():
    described = Adapter("test", 1, SQLITE, {"x": True}).describe()
    assert described == {
        "id": "test",
        "version": 1,
        "dialect": "sqlite",
        "capabilities": {"x": True},
    }
