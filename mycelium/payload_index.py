"""In-memory payload index for exact equality and membership filters.

The index is a conservative candidate selector, not a replacement for the
predicate compiler. A planner result is always a superset of the records that
can match; unsupported operators fall back to a full scan. This keeps
``MyceliumDB.search(where=...)`` correct while avoiding a full vector scan for
the common equality case.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

Canonical = tuple


def canonical(value: Any) -> Canonical:
    """Return a hashable value that follows JSON equality.

    Numbers compare numerically, so ``1`` and ``1.0`` share a key. Booleans
    are a separate kind from numbers. Lists and objects are recursive.
    """
    if isinstance(value, bool):
        return ("bool", value)
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            if math.isnan(value) or math.isinf(value):
                return ("number", repr(value))
            if value.is_integer():
                return ("number", int(value))
        return ("number", value)
    if isinstance(value, str):
        return ("string", value)
    if value is None:
        return ("null",)
    if isinstance(value, (list, tuple)):
        return ("list", tuple(canonical(item) for item in value))
    if isinstance(value, Mapping):
        return (
            "object",
            tuple(
                sorted(
                    (str(key), canonical(item)) for key, item in value.items()
                )
            ),
        )
    return ("other", repr(value))


class PayloadIndex:
    """Field -> canonical value -> keys, plus field-existence sets."""

    def __init__(self, keys, payloads):
        self._keys = set(keys)
        self._values: dict[str, dict[Canonical, set[str]]] = {}
        self._exists: dict[str, set[str]] = {}
        for key, payload in zip(keys, payloads):
            if not isinstance(payload, Mapping):
                continue
            for field, value in payload.items():
                if not isinstance(field, str):
                    continue
                self._exists.setdefault(field, set()).add(key)
                self._values.setdefault(field, {}).setdefault(
                    canonical(value), set()
                ).add(key)

    @property
    def all_keys(self) -> set[str]:
        return set(self._keys)

    def lookup(self, field: str, value: Any) -> set[str]:
        return set(self._values.get(field, {}).get(canonical(value), set()))

    def exists(self, field: str) -> set[str]:
        return set(self._exists.get(field, set()))

    def stats(self) -> dict:
        return {
            "keys": len(self._keys),
            "fields": len(self._values),
            "values": sum(len(values) for values in self._values.values()),
            "postings": sum(
                len(keys)
                for values in self._values.values()
                for keys in values.values()
            ),
        }


def _field_candidates(index: PayloadIndex, field: str, expected: Any):
    if isinstance(expected, Mapping):
        operators = [
            key
            for key in expected
            if isinstance(key, str) and key.startswith("$")
        ]
        if operators:
            checks = []
            for operator, operand in expected.items():
                if operator == "$eq":
                    checks.append(index.lookup(field, operand))
                elif operator == "$in":
                    if not isinstance(operand, (list, tuple)):
                        return None
                    checks.append(
                        set().union(
                            *(index.lookup(field, item) for item in operand)
                        )
                        if operand
                        else set()
                    )
                elif operator == "$exists":
                    if not isinstance(operand, bool):
                        return None
                    checks.append(
                        index.exists(field)
                        if operand
                        else index.all_keys - index.exists(field)
                    )
                else:
                    # $ne, $nin, and ordered comparisons still need a scan.
                    return None
            return set.intersection(*checks) if checks else None
    return index.lookup(field, expected)


def _node_candidates(index: PayloadIndex, where: Mapping):
    checks = []
    for key, value in where.items():
        if key == "$and":
            if not isinstance(value, list):
                return None
            candidates = index.all_keys
            restricted = False
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                child_candidates = _node_candidates(index, child)
                if child_candidates is not None:
                    candidates &= child_candidates
                    restricted = True
            if not restricted:
                return None
            checks.append(candidates)
        elif key == "$or":
            if not isinstance(value, list):
                return None
            union = set()
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                child_candidates = _node_candidates(index, child)
                if child_candidates is None:
                    return None
                union |= child_candidates
            checks.append(union)
        elif isinstance(key, str) and not key.startswith("$"):
            candidates = _field_candidates(index, key, value)
            if candidates is not None:
                checks.append(candidates)
        else:
            return None
    return set.intersection(*checks) if checks else None


def _field_plannable(expected: Any) -> bool:
    if isinstance(expected, Mapping):
        operators = [
            key
            for key in expected
            if isinstance(key, str) and key.startswith("$")
        ]
        if operators:
            return all(
                operator in {"$eq", "$in", "$exists"} for operator in operators
            )
    return True


def is_plannable(where) -> bool:
    """Return whether ``candidate_keys`` can use the index for this predicate."""
    if not isinstance(where, Mapping):
        return False
    checks = 0
    for key, value in where.items():
        if key == "$and":
            if not isinstance(value, list) or not value:
                return False
            if not any(
                isinstance(child, Mapping) and is_plannable(child)
                for child in value
            ):
                return False
        elif key == "$or":
            if not isinstance(value, list) or not value:
                return False
            if not all(
                isinstance(child, Mapping) and is_plannable(child)
                for child in value
            ):
                return False
        elif isinstance(key, str) and not key.startswith("$"):
            if not _field_plannable(value):
                return False
        else:
            return False
        checks += 1
    return checks > 0


def candidate_keys(where: Mapping | None, index: PayloadIndex):
    """Return a conservative candidate set, or ``None`` for a full scan."""
    if not isinstance(where, Mapping):
        return None
    return _node_candidates(index, where)
