"""Strict JSON-compatible payload checks shared by Python writers and readers.

Python's default JSON encoder accepts ``NaN`` and ``Infinity``, but neither is
valid JSON and Node's ``JSON.parse`` rejects a whole snapshot containing one.
Payloads are therefore checked before they enter a WAL or snapshot.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any


class PayloadNotJSONError(TypeError, ValueError):
    """A payload contains a value that is not valid JSON.

    TypeError matches the old ``json.dumps`` failure for unsupported objects;
    ValueError is what the sidecar already turns into a 400 response.
    """


def _check(value: Any, path: str, seen: set[int]) -> None:
    if value is None or isinstance(value, (bool, str, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise PayloadNotJSONError(f"{path} is not a finite JSON number")
        return
    if isinstance(value, (list, tuple, dict)):
        identity = id(value)
        if identity in seen:
            raise PayloadNotJSONError(f"{path} is circular")
        seen.add(identity)
        try:
            if isinstance(value, dict):
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise PayloadNotJSONError(
                            f"{path} has a non-string object key"
                        )
                    _check(item, f"{path}.{key}", seen)
            else:
                for index, item in enumerate(value):
                    _check(item, f"{path}[{index}]", seen)
        finally:
            seen.remove(identity)
        return
    raise PayloadNotJSONError(f"{path} has unsupported type {type(value).__name__}")


def validate_payload(payload: Any, path: str = "payload") -> Any:
    """Raise ``PayloadNotJSONError`` unless ``payload`` is strict JSON data."""
    _check(payload, path, set())
    return payload


def clone_payload(payload: Any, path: str = "payload") -> Any:
    """Return an owned strict-JSON copy of ``payload``.

    Lists and objects are copied recursively so later mutation by the caller
    cannot change stored state or a payload index. Accepted tuples are
    normalized to lists to match the JSON representation stored on disk.
    """
    seen: set[int] = set()

    def clone(value: Any, where: str) -> Any:
        kind = type(value)
        if value is None or kind is bool or kind is str or kind is int:
            return value
        if kind is float:
            if not math.isfinite(value):
                raise PayloadNotJSONError(f"{where} is not a finite JSON number")
            return value
        if kind is dict:
            identity = id(value)
            if identity in seen:
                raise PayloadNotJSONError(f"{where} is circular")
            seen.add(identity)
            try:
                result = {}
                for key, item in value.items():
                    if type(key) is not str and not isinstance(key, str):
                        raise PayloadNotJSONError(
                            f"{where} has a non-string object key"
                        )
                    item_kind = type(item)
                    if (
                        item is None
                        or item_kind is bool
                        or item_kind is int
                        or item_kind is str
                    ):
                        result[key] = item
                    elif item_kind is float:
                        if not math.isfinite(item):
                            raise PayloadNotJSONError(
                                f"{where}.{key} is not a finite JSON number"
                            )
                        result[key] = item
                    else:
                        result[key] = clone(item, f"{where}.{key}")
                return result
            finally:
                seen.remove(identity)
        if kind is list:
            identity = id(value)
            if identity in seen:
                raise PayloadNotJSONError(f"{where} is circular")
            seen.add(identity)
            try:
                result = []
                for index, item in enumerate(value):
                    item_kind = type(item)
                    if (
                        item is None
                        or item_kind is bool
                        or item_kind is int
                        or item_kind is str
                    ):
                        result.append(item)
                    elif item_kind is float:
                        if not math.isfinite(item):
                            raise PayloadNotJSONError(
                                f"{where}[{index}] is not a finite JSON number"
                            )
                        result.append(item)
                    else:
                        result.append(clone(item, f"{where}[{index}]"))
                return result
            finally:
                seen.remove(identity)
        if isinstance(value, bool) or isinstance(value, str):
            return value
        if isinstance(value, int):
            return int(value)
        if isinstance(value, float):
            if not math.isfinite(value):
                raise PayloadNotJSONError(f"{where} is not a finite JSON number")
            return float(value)
        if isinstance(value, Mapping):
            identity = id(value)
            if identity in seen:
                raise PayloadNotJSONError(f"{where} is circular")
            seen.add(identity)
            try:
                result = {}
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise PayloadNotJSONError(
                            f"{where} has a non-string object key"
                        )
                    result[key] = clone(item, f"{where}.{key}")
                return result
            finally:
                seen.remove(identity)
        if isinstance(value, (list, tuple)):
            identity = id(value)
            if identity in seen:
                raise PayloadNotJSONError(f"{where} is circular")
            seen.add(identity)
            try:
                return [
                    clone(item, f"{where}[{index}]")
                    for index, item in enumerate(value)
                ]
            finally:
                seen.remove(identity)
        raise PayloadNotJSONError(
            f"{where} has unsupported type {type(value).__name__}"
        )

    return clone(payload, path)


def json_equal(left: Any, right: Any) -> bool:
    """Compare two strict-JSON values with JSON semantics.

    Booleans never equal numbers; numbers compare numerically (``1 == 1.0``);
    object key order is ignored; arrays are ordered; tuples compare as arrays.
    """
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left is right
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, str) or isinstance(right, str):
        return isinstance(left, str) and isinstance(right, str) and left == right
    if isinstance(left, (int, float)) or isinstance(right, (int, float)):
        return (
            isinstance(left, (int, float))
            and isinstance(right, (int, float))
            and left == right
        )
    if isinstance(left, (list, tuple)) or isinstance(right, (list, tuple)):
        if not (
            isinstance(left, (list, tuple))
            and isinstance(right, (list, tuple))
            and len(left) == len(right)
        ):
            return False
        return all(json_equal(a, b) for a, b in zip(left, right))
    if isinstance(left, Mapping) or isinstance(right, Mapping):
        if not (isinstance(left, Mapping) and isinstance(right, Mapping)):
            return False
        if len(left) != len(right):
            return False
        for key, value in left.items():
            if not isinstance(key, str) or key not in right:
                return False
            if not json_equal(value, right[key]):
                return False
        return True
    return type(left) is type(right) and left == right
