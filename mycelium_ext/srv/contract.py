"""Typed sidecar function contract shared by Python, Julia, and other runtimes."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..validation import MAX_JSON_DEPTH, json_safe

SRV_CONTRACT_VERSION = 1
EFI_FORBIDDEN = "EFI_FORBIDDEN"
EFI_NOT_FOUND = "EFI_NOT_FOUND"
EFI_BAD_ARGUMENT = "EFI_BAD_ARGUMENT"
EFI_BAD_SCHEMA = "EFI_BAD_SCHEMA"
EFI_BAD_OUTPUT = "EFI_BAD_OUTPUT"
SRV_ERROR_STATUS = {
    EFI_FORBIDDEN: 403,
    EFI_NOT_FOUND: 404,
    EFI_BAD_ARGUMENT: 400,
    EFI_BAD_SCHEMA: 500,
    EFI_BAD_OUTPUT: 500,
}
_RESERVED = frozenset({"eval", "exec", "system", "run", "include", "require"})
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_MAX_SCHEMA_DEPTH = 32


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


def _typed_error(code: str, message: str) -> SrvError:
    return SrvError(code, message, SRV_ERROR_STATUS[code])


def _schema_error(message: str) -> SrvError:
    return _typed_error(EFI_BAD_SCHEMA, message)


def _schema_limit(schema: Mapping[str, Any], name: str, path: str) -> int | None:
    if name not in schema:
        return None
    value = schema[name]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise _schema_error(f"{path} {name} must be a non-negative integer")
    return value


def _schema_number(schema: Mapping[str, Any], name: str, path: str):
    if name not in schema:
        return None
    value = schema[name]
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _schema_error(f"{path} {name} must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise _schema_error(f"{path} {name} must be finite")
    return value


def _schema_pattern(schema: Mapping[str, Any], path: str):
    if "pattern" not in schema:
        return None
    pattern = schema["pattern"]
    if not isinstance(pattern, str):
        raise _schema_error(f"{path} pattern must be a string")
    try:
        return re.compile(pattern)
    except re.error as error:
        raise _schema_error(f"{path} pattern is invalid: {error}") from None


def _validate_value(
    value: Any,
    schema: Mapping[str, Any],
    path: str,
    *,
    code: str = "EFI_BAD_ARGUMENT",
    status: int = 400,
    _depth: int = 0,
    _seen: set[int] | None = None,
) -> None:
    if not isinstance(schema, Mapping):
        raise _schema_error(f"{path} schema must be an object")
    if _depth > _MAX_SCHEMA_DEPTH:
        raise _schema_error(f"{path} schema is nested too deeply")
    if isinstance(value, float) and not math.isfinite(value):
        raise SrvError(code, f"{path} must be finite", status)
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
        seen = _seen if _seen is not None else set()
        identity = id(value)
        if identity in seen:
            raise SrvError(code, f"{path} is circular", status)
        seen.add(identity)
        try:
            required = schema.get("required", [])
            if not isinstance(required, list) or any(
                not isinstance(name, str) for name in required
            ):
                raise _schema_error(f"{path} required must be a list of strings")
            for name in required:
                if name not in value:
                    raise SrvError(code, f"{path}.{name} is required", status)
            properties = schema.get("properties", {})
            if not isinstance(properties, Mapping):
                raise _schema_error(f"{path} properties must be an object")
            minimum_properties = _schema_limit(schema, "minProperties", path)
            maximum_properties = _schema_limit(schema, "maxProperties", path)
            if minimum_properties is not None and len(value) < minimum_properties:
                raise SrvError(code, f"{path} has too few properties", status)
            if maximum_properties is not None and len(value) > maximum_properties:
                raise SrvError(code, f"{path} has too many properties", status)
            for name, subschema in properties.items():
                if name in value:
                    _validate_value(
                        value[name],
                        subschema,
                        f"{path}.{name}",
                        code=code,
                        status=status,
                        _depth=_depth + 1,
                        _seen=seen,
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
                            item,
                            additional,
                            f"{path}.{name}",
                            code=code,
                            status=status,
                            _depth=_depth + 1,
                            _seen=seen,
                        )
        finally:
            seen.remove(identity)
    if isinstance(value, (list, tuple)):
        minimum_items = _schema_limit(schema, "minItems", path)
        maximum_items = _schema_limit(schema, "maxItems", path)
        if minimum_items is not None and len(value) < minimum_items:
            raise SrvError(code, f"{path} has too few items", status)
        if maximum_items is not None and len(value) > maximum_items:
            raise SrvError(code, f"{path} has too many items", status)
        if "items" in schema:
            items = schema["items"]
            if not isinstance(items, Mapping):
                raise _schema_error(f"{path} items must be an object")
            seen = _seen if _seen is not None else set()
            identity = id(value)
            if identity in seen:
                raise SrvError(code, f"{path} is circular", status)
            seen.add(identity)
            try:
                for index, item in enumerate(value):
                    _validate_value(
                        item,
                        items,
                        f"{path}[{index}]",
                        code=code,
                        status=status,
                        _depth=_depth + 1,
                        _seen=seen,
                    )
            finally:
                seen.remove(identity)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        minimum = _schema_number(schema, "minimum", path)
        maximum = _schema_number(schema, "maximum", path)
        if minimum is not None and value < minimum:
            raise SrvError(code, f"{path} must be >= {minimum}", status)
        if maximum is not None and value > maximum:
            raise SrvError(code, f"{path} must be <= {maximum}", status)
    if isinstance(value, str):
        minimum_length = _schema_limit(schema, "minLength", path)
        maximum_length = _schema_limit(schema, "maxLength", path)
        if minimum_length is not None and len(value) < minimum_length:
            raise SrvError(code, f"{path} is too short", status)
        if maximum_length is not None and len(value) > maximum_length:
            raise SrvError(code, f"{path} is too long", status)
        pattern = _schema_pattern(schema, path)
        if pattern is not None and pattern.search(value) is None:
            raise SrvError(code, f"{path} does not match the required pattern", status)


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
            raise _typed_error(EFI_FORBIDDEN, f"function is not callable: {name}")
        function = self._functions.get(name)
        if function is None:
            raise _typed_error(EFI_NOT_FOUND, f"unknown function: {name}")
        return function

    def call(self, name: str, args: Mapping[str, Any] | None = None) -> Any:
        if args is None:
            args = {}
        if not isinstance(args, Mapping):
            raise _typed_error(EFI_BAD_ARGUMENT, "args must be an object")
        function = self.get(name)
        try:
            json_safe(args, "args", max_depth=MAX_JSON_DEPTH)
        except ValueError as error:
            raise _typed_error(EFI_BAD_ARGUMENT, str(error)) from error
        _validate_value(args, function.input_schema, "args")
        try:
            result = function.handler(args)
        except SrvError:
            raise
        except (KeyError, TypeError, ValueError) as error:
            raise _typed_error(EFI_BAD_ARGUMENT, str(error)) from error
        try:
            json_safe(result, "result", max_depth=MAX_JSON_DEPTH)
        except ValueError as error:
            raise _typed_error(EFI_BAD_OUTPUT, str(error)) from error
        _validate_value(
            result,
            function.output_schema,
            "result",
            code=EFI_BAD_OUTPUT,
            status=SRV_ERROR_STATUS[EFI_BAD_OUTPUT],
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
    "EFI_BAD_ARGUMENT",
    "EFI_BAD_OUTPUT",
    "EFI_BAD_SCHEMA",
    "EFI_FORBIDDEN",
    "EFI_NOT_FOUND",
    "EfiFunction",
    "EfiRegistry",
    "SRV_CONTRACT_VERSION",
    "SRV_ERROR_STATUS",
    "SrvError",
    "SrvFunction",
    "SrvRegistry",
    "validate_srv_function",
]
