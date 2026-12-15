#!/usr/bin/env python3
"""Validate built-in extension manifests against the committed JSON schemas."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class SchemaError(ValueError):
    pass


def _resolve(root: Mapping[str, Any], ref: str) -> Mapping[str, Any]:
    if not ref.startswith("#/"):
        raise SchemaError(f"unsupported $ref: {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, Mapping) or part not in node:
            raise SchemaError(f"unresolved $ref: {ref}")
        node = node[part]
    if not isinstance(node, Mapping):
        raise SchemaError(f"$ref is not an object: {ref}")
    return node


def _matches_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, Mapping)
    if expected == "array":
        return isinstance(value, (list, tuple))
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    raise SchemaError(f"unsupported type: {expected}")


def validate(instance: Any, schema: Mapping[str, Any], root: Mapping[str, Any], path: str = "$") -> None:
    if "$ref" in schema:
        validate(instance, _resolve(root, schema["$ref"]), root, path)
        return
    expected = schema.get("type")
    if expected is not None:
        types = expected if isinstance(expected, list) else [expected]
        if not any(_matches_type(instance, item) for item in types):
            raise SchemaError(f"{path}: expected {expected}, got {type(instance).__name__}")
    if "enum" in schema and instance not in schema["enum"]:
        raise SchemaError(f"{path}: expected one of {schema['enum']!r}")
    if "const" in schema and instance != schema["const"]:
        raise SchemaError(f"{path}: expected {schema['const']!r}")
    if isinstance(instance, str):
        if "pattern" in schema and re.search(schema["pattern"], instance) is None:
            raise SchemaError(f"{path}: does not match {schema['pattern']!r}")
        if "minLength" in schema and len(instance) < schema["minLength"]:
            raise SchemaError(f"{path}: shorter than {schema['minLength']}")
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            raise SchemaError(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and instance > schema["maximum"]:
            raise SchemaError(f"{path}: above maximum {schema['maximum']}")
    if isinstance(instance, Mapping):
        required = schema.get("required", [])
        for name in required:
            if name not in instance:
                raise SchemaError(f"{path}: missing required {name!r}")
        properties = schema.get("properties", {})
        for name, subschema in properties.items():
            if name in instance:
                validate(instance[name], subschema, root, f"{path}.{name}")
        additional = schema.get("additionalProperties", True)
        if additional is False:
            for name in instance:
                if name not in properties:
                    raise SchemaError(f"{path}: unexpected property {name!r}")
        elif isinstance(additional, Mapping):
            for name, item in instance.items():
                if name not in properties:
                    validate(item, additional, root, f"{path}.{name}")
    if isinstance(instance, (list, tuple)) and "items" in schema:
        for index, item in enumerate(instance):
            validate(item, schema["items"], root, f"{path}[{index}]")


def _load(name: str) -> Mapping[str, Any]:
    return json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))


def manifests():
    from mycelium_ext.adapters import adapter_manifest
    from mycelium_ext.connectors import connector_manifest
    from mycelium_ext.srv import SRV_CONTRACT_VERSION, builtin_registry

    for item in adapter_manifest():
        yield "adapter", f"adapter:{item['id']}", item
    for item in connector_manifest():
        yield "connector", f"connector:{item['id']}", item
    yield "srv", "srv:manifest", {
        "contract": SRV_CONTRACT_VERSION,
        "functions": builtin_registry().manifest(),
    }


def main() -> int:
    from mycelium_ext.srv import builtin_registry

    schemas = {
        "adapter": _load("adapter.schema.json"),
        "connector": _load("connector.schema.json"),
        "srv": _load("srv.schema.json"),
    }
    errors = []
    counts = {"adapter": 0, "connector": 0, "srv": 0}
    for kind, label, manifest in manifests():
        counts[kind] += 1
        try:
            json.dumps(manifest, allow_nan=False, sort_keys=True)
            validate(manifest, schemas[kind], schemas[kind], label)
        except (SchemaError, TypeError, ValueError) as error:
            errors.append(f"{label}: {error}")
    from mycelium_ext.adapters import ADAPTERS
    from mycelium_ext.connectors import CONNECTORS

    for adapter in ADAPTERS.values():
        if adapter.id.split(".", 1)[0] != adapter.family:
            errors.append(f"adapter:{adapter.id}: id prefix does not match family")
    for connector in CONNECTORS.values():
        if (
            connector.default_adapter is not None
            and connector.default_adapter not in ADAPTERS
        ):
            errors.append(
                f"connector:{connector.id}: unknown default_adapter "
                f"{connector.default_adapter!r}"
            )
    names = [item["name"] for item in builtin_registry().manifest()]
    if len(names) != len(set(names)):
        errors.append("srv:manifest: duplicate function name")
    if errors:
        for error in errors:
            print(f"extension schema: {error}", file=sys.stderr)
        return 1
    print(
        "extension schemas: "
        f"{counts['adapter']} adapter(s), "
        f"{counts['connector']} connector(s), "
        f"{counts['srv']} srv manifest(s)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
