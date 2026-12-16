"""Typed sidecar function contract shared by Python, Julia, and future runtimes."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..validation import json_safe

SRV_CONTRACT_VERSION = 1
_RESERVED = frozenset({"eval", "exec", "system", "run", "include", "require"})
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")


class SrvError(Exception):
    """A typed sidecar error with a stable code and HTTP status."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _type_matches(value: Any, expected: str) -> bool:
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
    return False


def _schema_error(message: str) -> SrvError:
    return SrvError("EFI_BAD_SCHEMA", message, 500)


def _validate_value(
    value: Any,
    schema: Mapping[str, Any],
    path: str,
    *,
    code: str = "EFI_BAD_ARGUMENT",
    status: int = 400,
) -> None:
    if not isinstance(schema, Mapping):
        raise _schema_error(f"{path} schema must be an object")
    if not schema:
        return
    expected = schema.get("type")
    if expected is not None:
        if isinstance(expected, str):
            types = (expected,)
        elif isinstance(expected, list) and all(isinstance(item, str) for item in expected):
            types = tuple(expected)
        else:
            raise _schema_error(f"{path} schema type must be a string or list")
        if not any(_type_matches(value, item) for item in types):
            raise SrvError(code, f"{path} must be {expected}", status)
    if "enum" in schema and value not in schema["enum"]:
        raise SrvError(code, f"{path} must be one of {schema['enum']!r}", status)
    if isinstance(value, Mapping):
        required = schema.get("required", [])
        if not isinstance(required, list):
            raise _schema_error(f"{path} required must be a list")
        for name in required:
            if name not in value:
                raise SrvError(code, f"{path}.{name} is required", status)
        properties = schema.get("properties", {})
        if not isinstance(properties, Mapping):
            raise _schema_error(f"{path} properties must be an object")
        for name, subschema in properties.items():
            if name in value:
                _validate_value(
                    value[name], subschema, f"{path}.{name}", code=code, status=status
                )
        additional = schema.get("additionalProperties", True)
        if additional is False:
            for name in value:
                if name not in properties:
                    raise SrvError(code, f"{path}.{name} is not allowed", status)
        elif isinstance(additional, Mapping):
            for name, item in value.items():
                if name not in properties:
                    _validate_value(
                        item, additional, f"{path}.{name}", code=code, status=status
                    )
    if isinstance(value, (list, tuple)) and "items" in schema:
        items = schema["items"]
        if not isinstance(items, Mapping):
            raise _schema_error(f"{path} items must be an object")
        for index, item in enumerate(value):
            _validate_value(
                item, items, f"{path}[{index}]", code=code, status=status
            )
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SrvError(code, f"{path} must be >= {schema['minimum']}", status)
        if "maximum" in schema and value > schema["maximum"]:
            raise SrvError(code, f"{path} must be <= {schema['maximum']}", status)
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            raise SrvError(code, f"{path} is too short", status)


def validate_srv_function(function: "SrvFunction") -> None:
    """Reject a sidecar function that cannot be registered or safely served."""
    if not isinstance(function, SrvFunction):
        raise TypeError("function must be an SrvFunction")
    if not _NAME.fullmatch(function.name):
        raise ValueError(f"invalid srv function name: {function.name!r}")
    if function.name in _RESERVED:
        raise ValueError(f"reserved srv function name: {function.name!r}")
    if not isinstance(function.description, str) or not function.description.strip():
        raise ValueError("srv function description must be a non-empty string")
    if not callable(function.handler):
        raise TypeError("srv function handler must be callable")
    for name in ("input_schema", "output_schema"):
        schema = getattr(function, name)
        if not isinstance(schema, Mapping):
            raise ValueError(f"srv function {name} must be an object")
        json_safe(schema, f"srv.{name}")


@dataclass(frozen=True)
class SrvFunction:
    name: str
    description: str
    handler: Callable[[Mapping[str, Any]], Any]
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    output_schema: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_srv_function(self)

    def manifest(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": dict(self.input_schema),
            "output_schema": dict(self.output_schema),
        }


class SrvRegistry:
    """A closed set of named, typed functions. It never evaluates source text."""

    def __init__(self, functions=()):
        self._functions: dict[str, SrvFunction] = {}
        for function in functions:
            self.register(function)

    def register(self, function: SrvFunction, *, replace: bool = False) -> None:
        validate_srv_function(function)
        if function.name in self._functions and not replace:
            raise ValueError(f"srv function already registered: {function.name!r}")
        self._functions[function.name] = function

    def get(self, name: str) -> SrvFunction:
        if name in _RESERVED:
            raise SrvError("EFI_FORBIDDEN", f"function is not callable: {name}", 403)
        function = self._functions.get(name)
        if function is None:
            raise SrvError("EFI_NOT_FOUND", f"unknown function: {name}", 404)
        return function

    def call(self, name: str, args: Mapping[str, Any] | None = None) -> Any:
        if args is None:
            args = {}
        if not isinstance(args, Mapping):
            raise SrvError("EFI_BAD_ARGUMENT", "args must be an object", 400)
        function = self.get(name)
        _validate_value(args, function.input_schema, "args")
        try:
            result = function.handler(args)
        except SrvError:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise SrvError("EFI_BAD_ARGUMENT", str(error), 400) from error
        _validate_value(
            result,
            function.output_schema,
            "result",
            code="EFI_BAD_OUTPUT",
            status=500,
        )
        return result

    def manifest(self) -> list[dict]:
        return [
            self._functions[name].manifest()
            for name in sorted(self._functions)
        ]

    def names(self) -> list[str]:
        return sorted(self._functions)


EfiRegistry = SrvRegistry
EfiFunction = SrvFunction
__all__ = [
    "EfiFunction",
    "EfiRegistry",
    "SRV_CONTRACT_VERSION",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "validate_srv_function",
]
