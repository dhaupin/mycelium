"""Small shared validators for extension manifests and typed payloads."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

MAX_JSON_DEPTH = 64
MAX_JSON_NODES = 100_000
MAX_JSON_STRING = 1_000_000


def json_safe(
    value: Any,
    path: str = "value",
    *,
    max_depth: int = MAX_JSON_DEPTH,
    max_nodes: int = MAX_JSON_NODES,
    max_string: int = MAX_JSON_STRING,
) -> None:
    """Raise ValueError unless value is a bounded finite JSON tree.

    Objects must have string keys, numbers must be finite, and cyclic or
    excessively deep/large values are rejected before any encoding or remote
    call can consume them. ``tuple`` is accepted as a JSON array because the
    Python APIs historically accept it.
    """
    if (
        isinstance(max_depth, bool)
        or not isinstance(max_depth, int)
        or max_depth < 0
        or isinstance(max_nodes, bool)
        or not isinstance(max_nodes, int)
        or max_nodes < 1
        or isinstance(max_string, bool)
        or not isinstance(max_string, int)
        or max_string < 0
    ):
        raise ValueError("JSON validation limits must be non-negative integers")
    seen: set[int] = set()
    nodes = 0

    def check(item: Any, where: str, depth: int) -> None:
        nonlocal nodes
        if depth > max_depth:
            raise ValueError(f"{where} is nested too deeply (max {max_depth})")
        nodes += 1
        if nodes > max_nodes:
            raise ValueError(f"{path} has too many values (max {max_nodes})")
        if isinstance(item, Mapping):
            identity = id(item)
            if identity in seen:
                raise ValueError(f"{where} is circular")
            seen.add(identity)
            try:
                for key, nested in item.items():
                    if not isinstance(key, str):
                        raise ValueError(f"{where} keys must be strings")
                    check(nested, f"{where}.{key}", depth + 1)
            finally:
                seen.remove(identity)
            return
        if isinstance(item, (list, tuple)):
            identity = id(item)
            if identity in seen:
                raise ValueError(f"{where} is circular")
            seen.add(identity)
            try:
                for index, nested in enumerate(item):
                    check(nested, f"{where}[{index}]", depth + 1)
            finally:
                seen.remove(identity)
            return
        if isinstance(item, str):
            if len(item) > max_string:
                raise ValueError(
                    f"{where} is too long ({len(item)} chars, max {max_string})"
                )
            return
        if item is None or isinstance(item, (bool, int)):
            return
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError(f"{where} must be finite")
            return
        raise ValueError(f"{where} must be JSON-safe")

    check(value, path, 0)


__all__ = [
    "MAX_JSON_DEPTH",
    "MAX_JSON_NODES",
    "MAX_JSON_STRING",
    "json_safe",
]
