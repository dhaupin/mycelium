"""Strict JSON-compatible payload checks shared by Python writers and readers.

Python's default JSON encoder accepts ``NaN`` and ``Infinity``, but neither is
valid JSON and Node's ``JSON.parse`` rejects a whole snapshot containing one.
Payloads are therefore checked before they enter a WAL or snapshot.
"""

from __future__ import annotations

import math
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
