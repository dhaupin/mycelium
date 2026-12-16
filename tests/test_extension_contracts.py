"""Extension manifests are guided by schemas and gated at construction."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium_ext.adapters import Adapter, adapter_manifest
from mycelium_ext.connectors import (
    Binding,
    Connector,
    ConnectorSpec,
    Principal,
    connector_manifest,
    validate_connector,
)
from mycelium_ext.srv import SrvError, SrvFunction, SrvRegistry, builtin_registry

ROOT = Path(__file__).resolve().parent.parent


def test_builtin_manifests_are_json_safe_and_namespaced():
    for item in adapter_manifest():
        assert item["id"].split(".", 1)[0] == item["family"]
        json.dumps(item, allow_nan=False)
    for item in connector_manifest():
        assert item["id"].split(".", 1)[0] == item["family"]
        json.dumps(item, allow_nan=False)
    json.dumps(builtin_registry().manifest(), allow_nan=False)


def test_adapter_rejects_bad_manifest():
    with pytest.raises(ValueError, match="invalid adapter id"):
        Adapter("bad", 1, "bad", {}, {})
    with pytest.raises(ValueError, match="must start with family"):
        Adapter("demo.json", 1, "other", {}, {})
    with pytest.raises(ValueError, match="version"):
        Adapter("demo.json", 0, "demo", {}, {})
    with pytest.raises(ValueError, match="capabilities"):
        Adapter("demo.json", 1, "demo", {"stream": "yes"}, {})
    with pytest.raises(ValueError, match="JSON-safe"):
        Adapter("demo.json", 1, "demo", {}, {"value": object()})
    with pytest.raises(ValueError, match="finite"):
        Adapter("demo.json", 1, "demo", {}, {"value": float("nan")})


def test_connector_rejects_bad_manifest():
    with pytest.raises(ValueError, match="invalid connector id"):
        ConnectorSpec("bad", 1, "bad", "tcp", 1, None, "bad")
    with pytest.raises(ValueError, match="default_port"):
        ConnectorSpec("demo.tcp", 1, "demo", "tcp", 70000, "demo.json", "Demo")
    with pytest.raises(ValueError, match="description"):
        ConnectorSpec("demo.tcp", 1, "demo", "tcp", 1, "demo.json", "")
    with pytest.raises(ValueError, match="binding kind"):
        Binding("", "target")

    class MissingSpec(Connector):
        pass

    with pytest.raises(TypeError, match="ConnectorSpec"):
        validate_connector(MissingSpec())


def test_principal_rejects_empty_identity():
    with pytest.raises(ValueError, match="principal id"):
        Principal("")
    with pytest.raises(ValueError, match="principal roles"):
        Principal("reader", ("read", 1))


def test_srv_function_rejects_bad_contract_and_validates_payloads():
    with pytest.raises(ValueError, match="invalid srv function name"):
        SrvFunction("Bad Name", "bad", lambda args: args)
    with pytest.raises(ValueError, match="reserved srv function name"):
        SrvFunction("eval", "bad", lambda args: args)
    with pytest.raises(ValueError, match="description"):
        SrvFunction("ok", "", lambda args: args)
    with pytest.raises(ValueError, match="input_schema"):
        SrvFunction("ok", "ok", lambda args: args, input_schema=[])

    registry = builtin_registry()
    with pytest.raises(SrvError) as error:
        registry.call("l2_topk", {"query": "x", "rows": []})
    assert (error.value.code, error.value.status) == ("EFI_BAD_ARGUMENT", 400)

    bad = SrvRegistry()
    bad.register(
        SrvFunction(
            "bad",
            "bad output",
            lambda args: {"ok": "no"},
            {},
            {"type": "object", "properties": {"ok": {"type": "boolean"}}},
        )
    )
    with pytest.raises(SrvError) as error:
        bad.call("bad", {})
    assert (error.value.code, error.value.status) == ("EFI_BAD_OUTPUT", 500)

    malformed = SrvRegistry()
    malformed.register(
        SrvFunction(
            "malformed",
            "malformed schema",
            lambda args: {},
            {"type": "object", "properties": {"x": []}},
            {},
        )
    )
    with pytest.raises(SrvError) as error:
        malformed.call("malformed", {"x": 1})
    assert (error.value.code, error.value.status) == ("EFI_BAD_SCHEMA", 500)


def test_extension_schema_gate_passes():
    result = subprocess.run(
        [sys.executable, "scripts/check_extensions.py"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
