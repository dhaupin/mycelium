"""In-memory payload index for equality, membership, and ordered filters.

The index is a conservative candidate selector, not a replacement for the
predicate compiler. A planner result is always a superset of the records that
can match; unsupported operands fall back to a full scan. This keeps
``MyceliumDB.search(where=...)`` correct while avoiding a full vector scan for
the common scalar cases.
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right, insort
from collections.abc import Mapping
from typing import Any

Canonical = tuple
STATE_SCHEMA = "mycelium-payload-index@1"


def _canonical_to_state(value: Any) -> Any:
    if isinstance(value, tuple):
        return [_canonical_to_state(item) for item in value]
    return value


def _state_item(value: Any) -> Any:
    if isinstance(value, list):
        return tuple(_state_item(item) for item in value)
    return value


def _canonical_from_state(value: Any) -> Canonical:
    if not isinstance(value, list):
        raise ValueError("payload index value must be a JSON list")
    return tuple(_state_item(item) for item in value)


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
        self._ordered: dict[str, dict[str, list[tuple[Any, str]]]] = {}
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
                if isinstance(value, bool) or value is None:
                    continue
                if isinstance(value, (int, float)):
                    if isinstance(value, float) and math.isnan(value):
                        continue
                    kind = "number"
                elif isinstance(value, str):
                    kind = "string"
                else:
                    continue
                self._ordered.setdefault(field, {}).setdefault(kind, []).append(
                    (value, key)
                )
        for kinds in self._ordered.values():
            for entries in kinds.values():
                entries.sort(key=lambda entry: (entry[0], entry[1]))

    def to_state(self) -> dict:
        """Return a JSON-compatible posting state for snapshot persistence."""
        fields = {}
        for field in sorted(self._values):
            entries = []
            for value, keys in sorted(
                self._values[field].items(), key=lambda item: repr(item[0])
            ):
                entries.append(
                    {"value": _canonical_to_state(value), "keys": sorted(keys)}
                )
            fields[field] = entries
        return {"schema": STATE_SCHEMA, "fields": fields}

    @classmethod
    def from_state(cls, keys, state: dict) -> "PayloadIndex":
        """Restore a posting state and rebuild existence and ordered views."""
        if not isinstance(state, Mapping) or state.get("schema") != STATE_SCHEMA:
            raise ValueError("unsupported payload index state")
        key_set = set(keys)
        fields = state.get("fields")
        if not isinstance(fields, Mapping):
            raise ValueError("payload index fields must be an object")
        index = cls.__new__(cls)
        index._keys = key_set
        index._values = {}
        index._exists = {}
        index._ordered = {}
        for field, entries in fields.items():
            if not isinstance(field, str) or not isinstance(entries, list):
                raise ValueError("invalid payload index field")
            values = index._values.setdefault(field, {})
            exists = index._exists.setdefault(field, set())
            for entry in entries:
                if not isinstance(entry, Mapping):
                    raise ValueError("invalid payload index entry")
                value = _canonical_from_state(entry.get("value"))
                posting = entry.get("keys")
                if not isinstance(posting, list):
                    raise ValueError("payload index keys must be a list")
                if any(
                    not isinstance(key, str) or key not in key_set
                    for key in posting
                ):
                    raise ValueError("payload index names an unknown key")
                if not posting:
                    continue
                if value in values:
                    raise ValueError("duplicate payload index value")
                values[value] = set(posting)
                exists.update(posting)
                if value and value[0] == "number" and len(value) == 2:
                    operand = value[1]
                    if isinstance(operand, bool) or not isinstance(
                        operand, (int, float)
                    ):
                        continue
                    kind = "number"
                elif value and value[0] == "string" and len(value) == 2:
                    operand = value[1]
                    kind = "string"
                else:
                    continue
                index._ordered.setdefault(field, {}).setdefault(kind, []).extend(
                    (operand, key) for key in posting
                )
        for kinds in index._ordered.values():
            for entries in kinds.values():
                entries.sort(key=lambda entry: (entry[0], entry[1]))
        return index

    def _add_payload(self, key: str, payload) -> None:
        if not isinstance(payload, Mapping):
            return
        for field, value in payload.items():
            if not isinstance(field, str):
                continue
            self._exists.setdefault(field, set()).add(key)
            self._values.setdefault(field, {}).setdefault(
                canonical(value), set()
            ).add(key)
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, (int, float)):
                if isinstance(value, float) and math.isnan(value):
                    continue
                kind = "number"
            elif isinstance(value, str):
                kind = "string"
            else:
                continue
            insort(
                self._ordered.setdefault(field, {}).setdefault(kind, []),
                (value, key),
            )

    def _remove_payload(self, key: str, payload) -> None:
        if not isinstance(payload, Mapping):
            return
        for field, value in payload.items():
            if not isinstance(field, str):
                continue
            canonical_value = canonical(value)
            values = self._values.get(field)
            if values is not None:
                posting = values.get(canonical_value)
                if posting is not None:
                    posting.discard(key)
                    if not posting:
                        del values[canonical_value]
                if not values:
                    del self._values[field]
            exists = self._exists.get(field)
            if exists is not None:
                exists.discard(key)
                if not exists:
                    del self._exists[field]
            if isinstance(value, bool) or value is None:
                continue
            if isinstance(value, (int, float)):
                if isinstance(value, float) and math.isnan(value):
                    continue
                kind = "number"
            elif isinstance(value, str):
                kind = "string"
            else:
                continue
            entries = self._ordered.get(field, {}).get(kind)
            if entries is None:
                continue
            position = bisect_left(entries, (value, key))
            if position < len(entries) and entries[position] == (value, key):
                entries.pop(position)
            else:
                for position, entry in enumerate(entries):
                    if entry == (value, key):
                        entries.pop(position)
                        break
            if not entries:
                del self._ordered[field][kind]
                if not self._ordered[field]:
                    del self._ordered[field]

    def add(self, key: str, payload) -> None:
        """Index a new key; the caller owns the new-key decision."""
        if key in self._keys:
            raise ValueError(f"key already indexed: {key!r}")
        self._keys.add(key)
        self._add_payload(key, payload)

    def replace(self, key: str, old_payload, new_payload) -> None:
        """Replace one key's postings without rebuilding the index."""
        if key not in self._keys:
            raise KeyError(key)
        self._remove_payload(key, old_payload)
        self._add_payload(key, new_payload)

    def remove(self, key: str, payload) -> None:
        """Remove one key's postings without rebuilding the index."""
        self._remove_payload(key, payload)
        self._keys.discard(key)

    @property
    def all_keys(self) -> set[str]:
        return set(self._keys)

    def lookup(self, field: str, value: Any) -> set[str]:
        return set(self._values.get(field, {}).get(canonical(value), set()))

    def exists(self, field: str) -> set[str]:
        return set(self._exists.get(field, set()))

    def ordered(self, field: str, operator: str, operand: Any):
        if isinstance(operand, bool) or not isinstance(operand, (int, float, str)):
            return None
        if isinstance(operand, float) and math.isnan(operand):
            return None
        kind = "number" if isinstance(operand, (int, float)) else "string"
        entries = self._ordered.get(field, {}).get(kind, [])
        values = [value for value, _ in entries]
        if operator == "$gt":
            start, end = bisect_right(values, operand), len(values)
        elif operator == "$gte":
            start, end = bisect_left(values, operand), len(values)
        elif operator == "$lt":
            start, end = 0, bisect_left(values, operand)
        elif operator == "$lte":
            start, end = 0, bisect_right(values, operand)
        else:
            return None
        return {key for _, key in entries[start:end]}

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
                elif operator == "$ne":
                    checks.append(index.exists(field) - index.lookup(field, operand))
                elif operator == "$nin":
                    if not isinstance(operand, (list, tuple)):
                        return None
                    excluded = (
                        set().union(*(index.lookup(field, item) for item in operand))
                        if operand
                        else set()
                    )
                    checks.append(index.exists(field) - excluded)
                elif operator in {"$gt", "$gte", "$lt", "$lte"}:
                    candidates = index.ordered(field, operator, operand)
                    if candidates is None:
                        return None
                    checks.append(candidates)
                else:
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
            for operator, operand in expected.items():
                if operator in {"$exists"}:
                    if not isinstance(operand, bool):
                        return False
                elif operator in {"$in", "$nin"}:
                    if not isinstance(operand, (list, tuple)):
                        return False
                elif operator in {"$gt", "$gte", "$lt", "$lte"}:
                    if isinstance(operand, bool) or not isinstance(
                        operand, (int, float, str)
                    ):
                        return False
                    if isinstance(operand, float) and math.isnan(operand):
                        return False
                elif operator not in {"$eq", "$ne"}:
                    return False
            return True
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
