"""In-memory payload index for equality, membership, and ordered filters.

The index is a conservative candidate selector, not a replacement for the
predicate compiler. A planner result is always a superset of the records that
can match; unsupported operands fall back to a full scan. This keeps
``MyceliumDB.search(where=...)`` correct while avoiding a full vector scan for
the common scalar cases.
"""

from __future__ import annotations

import heapq
import math
import struct
from bisect import bisect_left, bisect_right, insort
from collections.abc import Mapping
from typing import Any

import numpy as np

_ABSENT = object()
Canonical = tuple
STATE_SCHEMA = "mycelium-payload-index@1"
BINARY_MAGIC = b"MYPI"
BINARY_VERSION = 1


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


def _ordered_kind(value: Any) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and math.isnan(value):
            return None
        return "number"
    if isinstance(value, str):
        return "string"
    return None


def _canonical_and_kind(value: Any) -> tuple[Canonical, str | None]:
    """Return ``(canonical(value), ordered_kind)`` in one type pass."""
    exact = type(value)
    if exact is str:
        return ("string", value), "string"
    if exact is int:
        return ("number", value), "number"
    if exact is float:
        if math.isnan(value):
            return ("number", repr(value)), None
        if math.isinf(value):
            return ("number", repr(value)), "number"
        if value.is_integer():
            return ("number", int(value)), "number"
        return ("number", value), "number"
    if exact is bool:
        return ("bool", value), None
    if value is None:
        return ("null",), None
    if isinstance(value, bool):
        return ("bool", value), None
    if isinstance(value, (int, float)):
        if isinstance(value, float):
            if math.isnan(value):
                return ("number", repr(value)), None
            if math.isinf(value):
                return ("number", repr(value)), "number"
            if value.is_integer():
                return ("number", int(value)), "number"
        return ("number", value), "number"
    if isinstance(value, str):
        return ("string", value), "string"
    return canonical(value), None


def _write_varint(buffer: bytearray, value: int) -> None:
    if value < 0:
        raise ValueError("payload index varint must be non-negative")
    while value >= 0x80:
        buffer.append((value & 0x7F) | 0x80)
        value >>= 7
    buffer.append(value)


def _read_varint(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while offset < len(data):
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7
        if shift > 4096:
            break
    raise ValueError("truncated payload index varint")


def _write_text(buffer: bytearray, value: str) -> None:
    encoded = value.encode("utf-8")
    _write_varint(buffer, len(encoded))
    buffer.extend(encoded)


def _read_text(data: bytes, offset: int) -> tuple[str, int]:
    length, offset = _read_varint(data, offset)
    end = offset + length
    if end > len(data):
        raise ValueError("truncated payload index text")
    try:
        return data[offset:end].decode("utf-8"), end
    except UnicodeDecodeError as error:
        raise ValueError("payload index text is not UTF-8") from error


def _write_canonical(buffer: bytearray, value: Canonical) -> None:
    if not isinstance(value, tuple) or not value:
        raise ValueError("payload index value is not canonical")
    kind = value[0]
    if kind == "null":
        buffer.append(0)
    elif kind == "bool":
        buffer.append(1 if value[1] else 2)
    elif kind == "number":
        operand = value[1]
        if isinstance(operand, bool):
            raise ValueError("boolean is not a canonical number")
        if isinstance(operand, int):
            buffer.append(3)
            _write_varint(
                buffer, operand * 2 if operand >= 0 else -operand * 2 - 1
            )
        elif isinstance(operand, float):
            buffer.append(4)
            buffer.extend(struct.pack("<d", operand))
        elif isinstance(operand, str):
            buffer.append(5)
            _write_text(buffer, operand)
        else:
            raise ValueError("unsupported canonical number")
    elif kind == "string":
        buffer.append(6)
        _write_text(buffer, value[1])
    elif kind == "list":
        buffer.append(7)
        _write_varint(buffer, len(value[1]))
        for item in value[1]:
            _write_canonical(buffer, item)
    elif kind == "object":
        buffer.append(8)
        _write_varint(buffer, len(value[1]))
        for key, item in value[1]:
            _write_text(buffer, key)
            _write_canonical(buffer, item)
    elif kind == "other":
        buffer.append(9)
        _write_text(buffer, value[1])
    else:
        raise ValueError(f"unsupported canonical value kind: {kind}")


def _read_canonical(data: bytes, offset: int) -> tuple[Canonical, int]:
    if offset >= len(data):
        raise ValueError("truncated payload index value")
    kind = data[offset]
    offset += 1
    if kind == 0:
        return ("null",), offset
    if kind == 1:
        return ("bool", False), offset
    if kind == 2:
        return ("bool", True), offset
    if kind == 3:
        encoded, offset = _read_varint(data, offset)
        return ("number", (encoded >> 1) ^ -(encoded & 1)), offset
    if kind == 4:
        end = offset + 8
        if end > len(data):
            raise ValueError("truncated payload index float")
        return ("number", struct.unpack("<d", data[offset:end])[0]), end
    if kind == 5:
        text, offset = _read_text(data, offset)
        return ("number", text), offset
    if kind == 6:
        text, offset = _read_text(data, offset)
        return ("string", text), offset
    if kind == 7:
        count, offset = _read_varint(data, offset)
        if count > len(data):
            raise ValueError("payload index list is too large")
        items = []
        for _ in range(count):
            item, offset = _read_canonical(data, offset)
            items.append(item)
        return ("list", tuple(items)), offset
    if kind == 8:
        count, offset = _read_varint(data, offset)
        if count > len(data):
            raise ValueError("payload index object is too large")
        items = []
        for _ in range(count):
            key, offset = _read_text(data, offset)
            item, offset = _read_canonical(data, offset)
            items.append((key, item))
        return ("object", tuple(items)), offset
    if kind == 9:
        text, offset = _read_text(data, offset)
        return ("other", text), offset
    raise ValueError(f"unknown payload index value kind: {kind}")


class _MaxKey:
    __slots__ = ()

    def __lt__(self, other):
        return False

    def __gt__(self, other):
        return True


_MAX_KEY = _MaxKey()


class PayloadIndex:
    """Field -> canonical value -> keys, plus field-existence sets."""

    _kinds_dirty = True
    _window_cache: dict | None = None

    @property
    def _ordered(self):
        if self._ordered_pending:
            self._materialize_ordered()
        return self._ordered_base

    @_ordered.setter
    def _ordered(self, value):
        self._ordered_base = value
        self._ordered_pending = {}
        self._ordered_page_cache = {}

    def _queue_ordered_delta(self, field, kind, removed, added) -> None:
        """Queue a sorted-view delta to apply when an ordered read needs it.

        Posting containers are always current. A bulk update does not need the
        sorted view until a query reads it, so accumulating per-key removals
        and additions postpones the O(field) list copy and coalesces several
        batches into one replacement. The pending map keeps the first removal
        of a base entry and the latest addition for each key; a key added and
        then removed by later batches cancels out.
        """
        if not removed and not added:
            return
        self._ordered_page_cache.clear()
        key = (field, kind)
        pending = self._ordered_pending.get(key)
        if removed:
            base_kinds = self._ordered_base.get(field)
            if base_kinds is None or kind not in base_kinds:
                if pending is None or not pending[1]:
                    raise KeyError(kind)
        if pending is None:
            pending = [[], {}]
            self._ordered_pending[key] = pending
        removed_list, added_map = pending
        if removed:
            for entry in removed:
                entry_key = entry[1]
                if added_map.get(entry_key) == entry:
                    del added_map[entry_key]
                else:
                    removed_list.append(entry)
        if added:
            for entry in added:
                added_map[entry[1]] = entry
        if not removed_list and not added_map:
            self._ordered_pending.pop(key, None)

    def has_ordered_field(self, field: str) -> bool:
        """Return True if an ordered view exists or has pending deltas."""
        if field in self._ordered_base:
            return True
        return any(pending_field == field for pending_field, _kind in self._ordered_pending)

    def has_single_ordered_kind(self, field: str) -> bool:
        """Return True when a field has one effective ordered kind."""
        base = self._ordered_base.get(field)
        if not base or len(base) != 1:
            return False
        kind = next(iter(base))
        return not any(
            pending_field == field and pending_kind != kind
            for pending_field, pending_kind in self._ordered_pending
        )

    def ordered_page_view(self, field: str):
        """Return a lazy page view without materializing pending deltas.

        The result is ``(kind, entries, removed, added)`` for a single-kind
        view: ``entries`` is the base sorted list, ``removed`` is a set of
        queued base entries (or ``None`` when nothing is pending), and
        ``added`` is the sorted list of queued additions. Complex pending
        shapes return ``None`` so callers can use the materialized property.
        """
        base = self._ordered_base.get(field)
        pending = self._ordered_pending
        if not pending:
            if not base or len(base) != 1:
                return None
            kind, entries = next(iter(base.items()))
            return kind, entries, None, None
        if not base or len(base) != 1:
            return None
        kind, entries = next(iter(base.items()))
        for pending_field, pending_kind in pending:
            if pending_field == field and pending_kind != kind:
                return None
        pending_item = pending.get((field, kind))
        if pending_item is None:
            return kind, entries, None, None
        removed_list, added_map = pending_item
        cache_key = (field, kind)
        cached = self._ordered_page_cache.get(cache_key)
        if cached is None:
            cached = (set(removed_list), sorted(added_map.values()))
            if len(self._ordered_page_cache) < 64:
                self._ordered_page_cache[cache_key] = cached
        removed, added = cached
        return kind, entries, removed, added

    def _materialize_ordered(self) -> None:
        """Apply queued ordered deltas in one pass per affected view."""
        pending = self._ordered_pending
        if not pending:
            return
        base = self._ordered_base
        try:
            for (field, kind), (removed_list, added_map) in pending.items():
                field_ordered = base.get(field)
                current = (
                    None if field_ordered is None else field_ordered.get(kind)
                )
                removed = removed_list
                added = list(added_map.values())
                if removed:
                    removed.sort()
                if added:
                    added.sort()
                if current is None:
                    if removed and not added:
                        raise KeyError(kind)
                    if not added:
                        continue
                    current = _add_sorted_entries([], added)
                    if field_ordered is None:
                        field_ordered = {}
                        base[field] = field_ordered
                    field_ordered[kind] = current
                    continue
                if removed and added:
                    kept = _replace_sorted_entries(current, removed, added)
                elif removed:
                    kept = _remove_sorted_entries(current, removed)
                else:
                    kept = _add_sorted_entries(current, added)
                if kept:
                    field_ordered[kind] = kept
                else:
                    del field_ordered[kind]
                    if not field_ordered:
                        del base[field]
        finally:
            pending.clear()
            self._ordered_page_cache.clear()

    def __init__(self, keys, payloads):
        self._window_cache = {}
        key_set = set(keys)
        values: dict[str, dict[Canonical, set[str]]] = {}
        exists: dict[str, set[str]] = {}
        ordered: dict[str, dict[str, list[tuple[Any, str]]]] = {}
        canonical_value = canonical
        for key, payload in zip(keys, payloads):
            if not isinstance(payload, Mapping):
                continue
            for field, value in payload.items():
                if not isinstance(field, str):
                    continue
                field_exists = exists.get(field)
                if field_exists is None:
                    field_exists = set()
                    exists[field] = field_exists
                field_exists.add(key)
                field_values = values.get(field)
                if field_values is None:
                    field_values = {}
                    values[field] = field_values
                encoded = canonical_value(value)
                posting = field_values.get(encoded)
                if posting is None:
                    posting = set()
                    field_values[encoded] = posting
                posting.add(key)
                if value is None or isinstance(value, bool):
                    continue
                if isinstance(value, (int, float)):
                    if isinstance(value, float) and math.isnan(value):
                        continue
                    kind = "number"
                elif isinstance(value, str):
                    kind = "string"
                else:
                    continue
                field_ordered = ordered.get(field)
                if field_ordered is None:
                    field_ordered = {}
                    ordered[field] = field_ordered
                entries = field_ordered.get(kind)
                if entries is None:
                    entries = []
                    field_ordered[kind] = entries
                entries.append((value, key))
        self._keys = key_set
        self._values = values
        self._exists = exists
        self._ordered = ordered
        self._sort_cache: dict[str, tuple] = {}
        for kinds in ordered.values():
            for entries in kinds.values():
                entries.sort()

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
        index._rebuild_ordered()
        return index

    def _rebuild_ordered(self) -> None:
        self._ordered = {}
        for field, values in self._values.items():
            for value, keys in values.items():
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
                self._ordered.setdefault(field, {}).setdefault(kind, []).extend(
                    (operand, key) for key in keys
                )
        for kinds in self._ordered.values():
            for entries in kinds.values():
                entries.sort()

    def to_binary(self, keys, payload_sha256: str) -> bytes:
        """Encode postings with key indexes and canonical values."""
        key_list = list(keys)
        if len(set(key_list)) != len(key_list):
            raise ValueError("payload index keys must be unique")
        key_to_index = {key: index for index, key in enumerate(key_list)}
        if (
            not isinstance(payload_sha256, str)
            or len(payload_sha256) != 64
            or any(character not in "0123456789abcdef" for character in payload_sha256)
        ):
            raise ValueError("payload index digest must be 64 lowercase hex")
        buffer = bytearray(BINARY_MAGIC)
        buffer.append(BINARY_VERSION)
        buffer.extend(bytes.fromhex(payload_sha256))
        fields = sorted(self._values)
        _write_varint(buffer, len(fields))
        for field in fields:
            _write_text(buffer, field)
            entries = sorted(
                self._values[field].items(), key=lambda item: repr(item[0])
            )
            _write_varint(buffer, len(entries))
            for value, posting in entries:
                _write_canonical(buffer, value)
                keys_sorted = sorted(posting)
                _write_varint(buffer, len(keys_sorted))
                for key in keys_sorted:
                    try:
                        key_index = key_to_index[key]
                    except KeyError:
                        raise ValueError(
                            f"payload index names an unknown key: {key!r}"
                        ) from None
                    _write_varint(buffer, key_index)
        return bytes(buffer)

    @classmethod
    def from_binary(cls, keys, data: bytes, payload_sha256: str | None = None):
        """Decode a binary posting state and rebuild ordered views."""
        if not isinstance(data, (bytes, bytearray)):
            raise ValueError("payload index binary state must be bytes")
        key_list = list(keys)
        key_set = set(key_list)
        if len(key_set) != len(key_list):
            raise ValueError("payload index keys must be unique")
        if not data.startswith(BINARY_MAGIC):
            raise ValueError("not a binary payload index state")
        offset = len(BINARY_MAGIC)
        if offset >= len(data):
            raise ValueError("truncated payload index version")
        version = data[offset]
        offset += 1
        if version != BINARY_VERSION:
            raise ValueError(f"unsupported payload index version: {version}")
        digest_end = offset + 32
        if digest_end > len(data):
            raise ValueError("truncated payload index digest")
        stored_digest = data[offset:digest_end].hex()
        offset = digest_end
        if payload_sha256 is not None and stored_digest != payload_sha256:
            raise ValueError("payload index digest mismatch")
        field_count, offset = _read_varint(data, offset)
        if field_count > len(data):
            raise ValueError("payload index field count is too large")
        index = cls.__new__(cls)
        index._keys = set(key_set)
        index._values = {}
        index._exists = {}
        index._ordered = {}
        for _ in range(field_count):
            field, offset = _read_text(data, offset)
            if field in index._values:
                raise ValueError("duplicate payload index field")
            value_count, offset = _read_varint(data, offset)
            if value_count > len(data):
                raise ValueError("payload index value count is too large")
            values = {}
            exists = set()
            for _ in range(value_count):
                value, offset = _read_canonical(data, offset)
                key_count, offset = _read_varint(data, offset)
                if key_count > len(data):
                    raise ValueError("payload index key count is too large")
                posting = set()
                for _ in range(key_count):
                    key_index, offset = _read_varint(data, offset)
                    if key_index >= len(key_list):
                        raise ValueError("payload index key index is out of range")
                    posting.add(key_list[key_index])
                if not posting:
                    continue
                if value in values:
                    raise ValueError("duplicate payload index value")
                values[value] = posting
                exists.update(posting)
            if values:
                index._values[field] = values
                index._exists[field] = exists
        if offset != len(data):
            raise ValueError("payload index has trailing bytes")
        index._rebuild_ordered()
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
            kind = _ordered_kind(value)
            if kind is None:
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
            kind = _ordered_kind(value)
            if kind is None:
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

    _WINDOW_CACHE_LIMIT = 8
    _WINDOW_CACHE_MAX_VALUES = 250_000

    def window_count(self, field: str, bounds, low, high):
        """Count ordered entries on ``field`` whose key is in ``low <= key < high``.

        ``low``/``high`` are a table key window, so they repeat across every
        count on that table. The window's values are filtered once per write
        and each count is then a pair of bisections.
        """
        kinds = set()
        for operator, operand in bounds:
            if isinstance(operand, bool) or not isinstance(
                operand, (int, float, str)
            ):
                return None
            if isinstance(operand, float) and math.isnan(operand):
                return None
            kinds.add("number" if isinstance(operand, (int, float)) else "string")
        if len(kinds) > 1:
            return 0
        values = self._window_values(field, kinds.pop(), low, high)
        if values is None:
            return None
        start, end = 0, len(values)
        for operator, operand in bounds:
            if operator == "$gte":
                start = max(start, bisect_left(values, operand))
            elif operator == "$gt":
                start = max(start, bisect_right(values, operand))
            elif operator == "$lte":
                end = min(end, bisect_right(values, operand))
            elif operator == "$lt":
                end = min(end, bisect_left(values, operand))
            elif operator == "$eq":
                start = max(start, bisect_left(values, operand))
                end = min(end, bisect_right(values, operand))
            else:
                return None
        return max(0, end - start)

    def _window_values(self, field: str, kind: str, low, high):
        """Return the sorted values of ``field`` in one key window, cached."""
        cache = self._window_cache
        if cache is None:
            cache = self._window_cache = {}
        cache_key = (field, kind, low, high)
        cached = cache.get(cache_key)
        if cached is None:
            entries = self._ordered.get(field, {}).get(kind)
            if entries is None:
                return None
            cached = [
                value
                for value, key in entries
                if (low is None or key >= low) and (high is None or key < high)
            ]
            if len(cached) > self._WINDOW_CACHE_MAX_VALUES:
                # A window this wide is cheaper to filter than to keep: the
                # caller gets the answer and the list is dropped.
                return cached
            if len(cache) >= self._WINDOW_CACHE_LIMIT:
                cache.clear()
            cache[cache_key] = cached
        return cached

    def add(self, key: str, payload) -> None:
        self._invalidate_kinds()
        """Index a new key; the caller owns the new-key decision."""
        if key in self._keys:
            raise ValueError(f"key already indexed: {key!r}")
        self._keys.add(key)
        self._add_payload(key, payload)

    def add_many(self, keys, payloads) -> None:
        self._invalidate_kinds()
        """Index many new keys, merging each affected ordered list once.

        Sequential :meth:`add` calls use ``insort`` for every numeric or string
        value, which is quadratic for a large batch. This validates all keys
        before mutating, updates postings/existence in one pass, then merges
        sorted batches into the ordered views. The result is identical to
        calling :meth:`add` in the same order.
        """
        key_list = list(keys)
        payload_list = list(payloads)
        if len(key_list) != len(payload_list):
            raise ValueError("keys and payloads must have the same length")
        seen: set[str] = set()
        for key in key_list:
            if not isinstance(key, str):
                raise TypeError("keys must be strings")
            if key in self._keys or key in seen:
                raise ValueError(f"key already indexed: {key!r}")
            seen.add(key)
        if not key_list:
            return
        self._keys.update(seen)
        new_ordered: dict[tuple[str, str], list[tuple[Any, str]]] = {}
        for key, payload in zip(key_list, payload_list):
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
                new_ordered.setdefault((field, kind), []).append((value, key))
        for (field, kind), entries in new_ordered.items():
            entries.sort(key=lambda entry: (entry[0], entry[1]))
            existing = self._ordered.setdefault(field, {}).get(kind)
            if existing is None:
                self._ordered[field][kind] = entries
            else:
                self._ordered[field][kind] = list(heapq.merge(existing, entries))

    def replace(self, key: str, old_payload, new_payload) -> None:
        self._invalidate_kinds()
        """Replace one key's postings without rebuilding the index."""
        if key not in self._keys:
            raise KeyError(key)
        self._remove_payload(key, old_payload)
        self._add_payload(key, new_payload)

    def replace_many(self, items) -> None:
        self._invalidate_kinds()
        """Replace many keys' postings, diffing every field.

        ``items`` yields ``(key, old_payload, new_payload)``. The result equals
        calling :meth:`replace` on each item; an unchanged field keeps its
        postings, and each affected ordered view is merged once. A caller that
        already knows which fields changed uses :meth:`replace_many_delta`
        instead of paying for the diff.
        """
        prepared = []
        for key, old, new in items:
            old = old if isinstance(old, Mapping) else {}
            new = new if isinstance(new, Mapping) else {}
            prepared.append((key, old, new, set(old) | set(new)))
        self.replace_many_delta(prepared)

    def replace_many_delta(self, items) -> None:
        self._invalidate_kinds()
        """Replace many keys' postings when the changed fields are known.

        ``items`` yields ``(key, old_payload, new_payload, fields)`` where
        ``fields`` names every field the caller may have changed; fields
        outside it keep their postings untouched. The CALLER owns that
        invariant: a field that changed but is not listed leaves a stale
        posting, which a rebuilt index reports as a mismatch. ``verify()``
        compares against a rebuild, so a wrong hint is caught there rather
        than silently trusted forever.
        """
        prepared = list(items)
        if not prepared:
            return
        for key, _old, _new, _fields in prepared:
            if key not in self._keys:
                raise KeyError(key)
        removals = []
        additions = []
        for key, old, new, fields in prepared:
            old = old if isinstance(old, Mapping) else {}
            new = new if isinstance(new, Mapping) else {}
            for field in fields:
                if not isinstance(field, str):
                    continue
                old_value = old.get(field, _ABSENT)
                new_value = new.get(field, _ABSENT)
                if old_value is new_value:
                    continue
                if old_value is _ABSENT:
                    if new_value is not _ABSENT:
                        encoded, kind = _canonical_and_kind(new_value)
                        additions.append(
                            (key, field, new_value, encoded, kind)
                        )
                    continue
                old_encoded, old_kind = _canonical_and_kind(old_value)
                if new_value is _ABSENT:
                    removals.append(
                        (key, field, old_value, old_encoded, old_kind)
                    )
                    continue
                new_encoded, new_kind = _canonical_and_kind(new_value)
                if old_encoded == new_encoded:
                    continue
                removals.append(
                    (key, field, old_value, old_encoded, old_kind)
                )
                additions.append(
                    (key, field, new_value, new_encoded, new_kind)
                )
        if removals and additions:
            self._apply_flat_delta(removals, additions)
        else:
            if removals:
                self._apply_flat_prepared(removals, add=False)
            if additions:
                self._apply_flat_prepared(additions, add=True)

    def _apply_flat_delta(self, removals, additions) -> None:
        """Apply removals and additions with one ordered-list copy per view.

        The postings update matches calling ``_apply_flat_prepared`` once with
        ``add=False`` and once with ``add=True``. Ordered views remove and
        insert in a single sorted pass instead of copying the full list twice.
        """
        ordered_removals: dict = {}
        ordered_additions: dict = {}
        values_by_field = self._values
        exists_by_field = self._exists
        last_field = _ABSENT
        values = None
        exists = None
        for key, field, value, canonical_value, kind in removals:
            if field != last_field:
                last_field = field
                values = values_by_field.get(field)
                exists = exists_by_field.get(field)
            if values is not None:
                posting = values.get(canonical_value)
                if posting is not None:
                    posting.discard(key)
                    if not posting:
                        del values[canonical_value]
                        if not values:
                            del values_by_field[field]
                            values = None
            if exists is not None:
                exists.discard(key)
                if not exists:
                    del exists_by_field[field]
                    exists = None
            if kind is not None:
                ordered_removals.setdefault((field, kind), []).append(
                    (value, key)
                )
        last_field = _ABSENT
        values = None
        exists = None
        for key, field, value, canonical_value, kind in additions:
            if field != last_field:
                last_field = field
                values = values_by_field.get(field)
                exists = exists_by_field.get(field)
            if exists is None:
                exists = set()
                exists_by_field[field] = exists
            exists.add(key)
            if values is None:
                values = {}
                values_by_field[field] = values
            posting = values.get(canonical_value)
            if posting is None:
                posting = set()
                values[canonical_value] = posting
            posting.add(key)
            if kind is not None:
                ordered_additions.setdefault((field, kind), []).append(
                    (value, key)
                )
        ordered_keys = list(ordered_removals) + [
            field_kind
            for field_kind in ordered_additions
            if field_kind not in ordered_removals
        ]
        for field_kind in ordered_keys:
            field, kind = field_kind
            self._queue_ordered_delta(
                field,
                kind,
                ordered_removals.get(field_kind),
                ordered_additions.get(field_kind),
            )

    def _apply_fields(self, items, *, add: bool) -> None:
        """Apply per-field postings, merging each ordered view once."""
        flat = [
            (key, field, value)
            for key, fields in items
            for field, value in fields.items()
        ]
        if flat:
            self._apply_flat(flat, add=add)

    def _apply_flat(self, entries, *, add: bool) -> None:
        """Apply ``(key, field, value)`` postings, merging each ordered view once."""
        prepared = []
        for key, field, value in entries:
            encoded, kind = _canonical_and_kind(value)
            prepared.append((key, field, value, encoded, kind))
        if prepared:
            self._apply_flat_prepared(prepared, add=add)

    def _apply_flat_prepared(self, entries, *, add: bool) -> None:
        """Apply entries that already carry canonical value and ordered kind.

        ``entries`` yields ``(key, field, value, canonical_value, kind)``.
        Posting containers are kept for consecutive entries on one field, and
        ordered views merge sorted runs instead of sorting the whole list.
        """
        ordered_changes: dict = {}
        values_by_field = self._values
        exists_by_field = self._exists
        last_field = _ABSENT
        values = None
        exists = None
        for key, field, value, canonical_value, kind in entries:
            if field != last_field:
                last_field = field
                values = values_by_field.get(field)
                exists = exists_by_field.get(field)
            if add:
                if exists is None:
                    exists = set()
                    exists_by_field[field] = exists
                exists.add(key)
                if values is None:
                    values = {}
                    values_by_field[field] = values
                posting = values.get(canonical_value)
                if posting is None:
                    posting = set()
                    values[canonical_value] = posting
                posting.add(key)
            else:
                if values is not None:
                    posting = values.get(canonical_value)
                    if posting is not None:
                        posting.discard(key)
                        if not posting:
                            del values[canonical_value]
                            if not values:
                                del values_by_field[field]
                                values = None
                if exists is not None:
                    exists.discard(key)
                    if not exists:
                        del exists_by_field[field]
                        exists = None
            if kind is not None:
                ordered_changes.setdefault((field, kind), []).append(
                    (value, key)
                )
        for (field, kind), changed in ordered_changes.items():
            if add:
                self._queue_ordered_delta(field, kind, None, changed)
            else:
                self._queue_ordered_delta(field, kind, changed, None)

    def remove(self, key: str, payload) -> None:
        self._invalidate_kinds()
        """Remove one key's postings without rebuilding the index."""
        self._remove_payload(key, payload)
        self._keys.discard(key)

    def remove_many(self, items) -> None:
        self._invalidate_kinds()
        """Remove ``(key, payload)`` pairs in bulk without rebuilding the index."""
        removed: set[str] = set()
        ordered_keys: set[tuple[str, str]] = set()
        for key, payload in items:
            removed.add(key)
            if not isinstance(payload, Mapping):
                continue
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
                kind = _ordered_kind(value)
                if kind is not None:
                    ordered_keys.add((field, kind))
        if not removed:
            return
        self._keys.difference_update(removed)
        for field, kind in ordered_keys:
            field_ordered = self._ordered.get(field)
            if field_ordered is None:
                continue
            entries = field_ordered.get(kind)
            if entries is None:
                continue
            kept = [entry for entry in entries if entry[1] not in removed]
            if kept:
                field_ordered[kind] = kept
            else:
                del field_ordered[kind]
                if not field_ordered:
                    del self._ordered[field]

    @property
    def all_keys(self) -> set[str]:
        return set(self._keys)

    def lookup(self, field: str, value: Any) -> set[str]:
        return set(self._values.get(field, {}).get(canonical(value), set()))

    def exists(self, field: str) -> set[str]:
        return set(self._exists.get(field, set()))

    def ordered_bounds(self, field: str, operator: str, operand: Any):
        if isinstance(operand, bool) or not isinstance(operand, (int, float, str)):
            return None
        if isinstance(operand, float) and math.isnan(operand):
            return None
        kind = "number" if isinstance(operand, (int, float)) else "string"
        entries = self._ordered.get(field, {}).get(kind, [])
        if operator == "$gt":
            start, end = bisect_right(entries, (operand, _MAX_KEY)), len(entries)
        elif operator == "$gte":
            start, end = bisect_left(entries, (operand,)), len(entries)
        elif operator == "$lt":
            start, end = 0, bisect_left(entries, (operand,))
        elif operator == "$lte":
            start, end = 0, bisect_right(entries, (operand, _MAX_KEY))
        else:
            return None
        return start, end

    def ordered(self, field: str, operator: str, operand: Any):
        bounds = self.ordered_bounds(field, operator, operand)
        if bounds is None:
            return None
        kind = "number" if isinstance(operand, (int, float)) else "string"
        entries = self._ordered.get(field, {}).get(kind, [])
        start, end = bounds
        return {key for _, key in entries[start:end]}

    def field_kinds(self, field: str) -> set[str]:
        """Return the value kinds (number/string/bool/null) held for ``field``.

        The walk over every distinct value is done once per write, not once per
        query: a range query asks this on the way to a plan, and a field with
        one value per row made that walk the whole cost of the query.
        """
        if self._kinds_dirty or not hasattr(self, "_kind_cache"):
            cache = {}
            for name, values in self._values.items():
                cache[name] = {
                    key[0] for key in values if isinstance(key, tuple)
                }
            self._kind_cache = cache
            self._kinds_dirty = False
        return set(self._kind_cache.get(field, ()))

    def _invalidate_kinds(self) -> None:
        self._kinds_dirty = True
        sort_cache = getattr(self, "_sort_cache", None)
        if sort_cache is None:
            self._sort_cache = {}
        else:
            sort_cache.clear()
        if self._window_cache is not None:
            self._window_cache.clear()

    def sort_keys(self, field: str, entries, make_key):
        """Return one precomputed sort key per ordered entry of ``field``.

        An ordered page selects from a tie run on every execution, so the
        per-key decoration is paid once per index state rather than once per
        key per query. The cache is dropped whenever the index mutates.
        """
        if not entries:
            return None
        cache = getattr(self, "_sort_cache", None)
        if cache is None:
            cache = self._sort_cache = {}
        cached = cache.get(field)
        if cached is not None and cached[0] is entries and len(cached[1]) == len(entries):
            return cached[1]
        keys = [make_key(key) for _value, key in entries]
        cache[field] = (entries, keys)
        return keys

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


def _intersect(checks: list[set[str]]) -> set[str]:
    if not checks:
        return set()
    checks.sort(key=len)
    result = checks[0]
    for other in checks[1:]:
        result.intersection_update(other)
        if not result:
            break
    return result


def _posting(index: PayloadIndex, field: str, value: Any):
    return index._values.get(field, {}).get(canonical(value))


def _exact_scalar(value: Any) -> bool:
    if value is None or isinstance(value, (bool, str)):
        return True
    if isinstance(value, (int, float)):
        return not isinstance(value, bool) and not (
            isinstance(value, float) and not math.isfinite(value)
        )
    return False


_RANGE_OPERATORS = ("$gt", "$gte", "$lt", "$lte")


def _range_slice(index: PayloadIndex, field: str, bounds):
    """Return ``(entries, start, end)`` for range bounds on one field.

    Each bound narrows the same sorted ordered list, so the intersection is
    one slice from the largest lower bound to the smallest upper bound.
    Unsupported bounds return ``None``. Mixed number and string bounds, or an
    empty interval, return an empty slice.
    """
    intervals = []
    kinds = set()
    for operator, operand in bounds:
        if isinstance(operand, bool) or not isinstance(
            operand, (int, float, str)
        ):
            return None
        if isinstance(operand, float) and math.isnan(operand):
            return None
        kinds.add("number" if isinstance(operand, (int, float)) else "string")
        pair = index.ordered_bounds(field, operator, operand)
        if pair is None:
            return None
        intervals.append(pair)
    if not intervals or len(kinds) > 1:
        return [], 0, 0
    start = max(interval[0] for interval in intervals)
    end = min(interval[1] for interval in intervals)
    if end <= start:
        return [], 0, 0
    kind = next(iter(kinds))
    entries = index._ordered.get(field, {}).get(kind, [])
    return entries, start, end


def _range_candidates(index: PayloadIndex, field: str, bounds, within=None):
    """Build or filter one key set for all range bounds on a field.

    When ``within`` is given, only keys already in that set are returned.
    If the range covers most of the field's ordered keys and every existing
    key is ordered, scan the small outside slice instead of the wide inside
    slice.
    """
    slice_info = _range_slice(index, field, bounds)
    if slice_info is None:
        return None
    entries, start, end = slice_info
    if within is None:
        return {key for _, key in entries[start:end]}
    if not within:
        return set()
    exists = index._exists.get(field)
    if exists is not None and len(entries) == len(exists):
        slice_len = end - start
        complement_len = len(entries) - slice_len
        if complement_len < slice_len:
            if complement_len == 0 and len(exists) == len(index._keys):
                return set(within)
            outside = {key for _, key in entries[:start]}
            outside.update(key for _, key in entries[end:])
            return {
                key for key in within if key in exists and key not in outside
            }
    return {key for _, key in entries[start:end] if key in within}


def _flatten_exact_and(children):
    """Flatten nested exact ``$and`` nodes so their bounds can share a slice."""
    flat = []
    for child in children:
        if not isinstance(child, Mapping):
            return None
        if len(child) == 1 and "$and" in child:
            nested = child["$and"]
            if not isinstance(nested, list) or not nested:
                return None
            sub = _flatten_exact_and(nested)
            if sub is None:
                return None
            flat.extend(sub)
        else:
            flat.append(child)
    return flat


def _exact_field_candidates(index: PayloadIndex, field: str, expected: Any):
    if not isinstance(expected, Mapping):
        if not _exact_scalar(expected):
            return None
        posting = _posting(index, field, expected)
        return set(posting) if posting else set()
    operators = [
        key for key in expected if isinstance(key, str) and key.startswith("$")
    ]
    if not operators or len(operators) != len(expected):
        return None
    checks = []
    ranges = []
    for operator, operand in expected.items():
        if operator == "$exists":
            if not isinstance(operand, bool):
                return None
            if operand:
                checks.append(set(index._exists.get(field, ())))
            else:
                checks.append(index._keys - index._exists.get(field, set()))
            continue
        if operator in {"$eq", "$ne"}:
            if not _exact_scalar(operand):
                return None
            posting = _posting(index, field, operand)
            if operator == "$eq":
                checks.append(set(posting) if posting else set())
            else:
                candidates = set(index._exists.get(field, ()))
                if posting:
                    candidates.difference_update(posting)
                checks.append(candidates)
            continue
        if operator in {"$in", "$nin"}:
            if not isinstance(operand, (list, tuple)):
                return None
            if not all(_exact_scalar(item) for item in operand):
                return None
            if operator == "$in":
                candidates = set()
                for item in operand:
                    posting = _posting(index, field, item)
                    if posting:
                        candidates.update(posting)
            else:
                candidates = set(index._exists.get(field, ()))
                for item in operand:
                    posting = _posting(index, field, item)
                    if posting:
                        candidates.difference_update(posting)
            checks.append(candidates)
            continue
        if operator in _RANGE_OPERATORS:
            ranges.append((operator, operand))
            continue
        return None
    if ranges:
        candidates = _range_candidates(index, field, ranges)
        if candidates is None:
            return None
        checks.append(candidates)
    return _intersect(checks) if checks else None


def _posting_count(
    posting, low: str | None = None, high: str | None = None
) -> int:
    if not posting:
        return 0
    if low is None:
        if high is None:
            return len(posting)
        return sum(1 for key in posting if key < high)
    if high is None:
        return sum(1 for key in posting if key >= low)
    return sum(1 for key in posting if low <= key < high)


def _ordered_count(
    entries,
    start: int,
    end: int,
    low: str | None = None,
    high: str | None = None,
) -> int:
    if end <= start:
        return 0
    if low is None:
        if high is None:
            return end - start
        return sum(
            1 for position in range(start, end) if entries[position][1] < high
        )
    if high is None:
        return sum(
            1 for position in range(start, end) if entries[position][1] >= low
        )
    return sum(
        1
        for position in range(start, end)
        if low <= entries[position][1] < high
    )


def _exact_set_count(
    index: PayloadIndex,
    field: str,
    values,
    low: str | None = None,
    high: str | None = None,
) -> int:
    field_values = index._values.get(field)
    if field_values is None:
        return 0
    seen: set[Canonical] = set()
    total = 0
    for value in values:
        encoded = canonical(value)
        if encoded in seen:
            continue
        seen.add(encoded)
        posting = field_values.get(encoded)
        if posting:
            total += _posting_count(posting, low, high)
    return total


def _exact_field_count(
    index: PayloadIndex,
    field: str,
    expected: Any,
    low: str | None = None,
    high: str | None = None,
):
    if not isinstance(expected, Mapping):
        if not _exact_scalar(expected):
            return None
        posting = _posting(index, field, expected)
        return _posting_count(posting, low, high)
    operators = [
        key for key in expected if isinstance(key, str) and key.startswith("$")
    ]
    if not operators or len(operators) != len(expected):
        return None
    if all(operator in _RANGE_OPERATORS for operator in expected):
        if low is not None or high is not None:
            counted = index.window_count(field, list(expected.items()), low, high)
            if counted is not None:
                return counted
        slice_info = _range_slice(index, field, list(expected.items()))
        if slice_info is None:
            return None
        entries, start, end = slice_info
        return _ordered_count(entries, start, end, low, high)
    if len(operators) != 1:
        return None
    operator = operators[0]
    operand = expected[operator]
    if operator == "$exists":
        if not isinstance(operand, bool):
            return None
        exists = _posting_count(index._exists.get(field), low, high)
        if operand:
            return exists
        return _posting_count(index._keys, low, high) - exists
    if operator in {"$eq", "$ne"}:
        if not _exact_scalar(operand):
            return None
        posting = _posting(index, field, operand)
        count = _posting_count(posting, low, high)
        if operator == "$eq":
            return count
        return _posting_count(index._exists.get(field), low, high) - count
    if operator in {"$in", "$nin"}:
        if not isinstance(operand, (list, tuple)):
            return None
        if not all(_exact_scalar(item) for item in operand):
            return None
        count = _exact_set_count(index, field, operand, low, high)
        if operator == "$in":
            return count
        return _posting_count(index._exists.get(field), low, high) - count
    if operator in {"$gt", "$gte", "$lt", "$lte"}:
        bounds = index.ordered_bounds(field, operator, operand)
        if bounds is None:
            return None
        start, end = bounds
        kind = "number" if isinstance(operand, (int, float)) else "string"
        entries = index._ordered.get(field, {}).get(kind, [])
        return _ordered_count(entries, start, end, low, high)
    return None


def _exact_node_count(
    index: PayloadIndex,
    where: Mapping,
    low: str | None = None,
    high: str | None = None,
):
    if not isinstance(where, Mapping) or len(where) != 1:
        return None
    key, value = next(iter(where.items()))
    if not isinstance(key, str) or key.startswith("$"):
        return None
    return _exact_field_count(index, key, value, low, high)


def _exact_node_candidates(index: PayloadIndex, where: Mapping):
    checks = []
    for key, value in where.items():
        if key == "$and":
            if not isinstance(value, list) or not value:
                return None
            flat = _flatten_exact_and(value)
            if flat is None:
                return None
            and_checks = []
            range_groups = {}
            for child in flat:
                if len(child) == 1:
                    field, expected = next(iter(child.items()))
                    if (
                        isinstance(field, str)
                        and not field.startswith("$")
                        and isinstance(expected, Mapping)
                        and expected
                        and all(
                            isinstance(operator, str)
                            and operator in _RANGE_OPERATORS
                            for operator in expected
                        )
                    ):
                        range_groups.setdefault(field, []).extend(
                            expected.items()
                        )
                        continue
                candidates = _exact_node_candidates(index, child)
                if candidates is None:
                    return None
                and_checks.append(candidates)
            candidate_scope = _intersect(and_checks) if and_checks else None
            if range_groups:
                ordered_ranges = []
                for field, expected in range_groups.items():
                    slice_info = _range_slice(index, field, expected)
                    if slice_info is None:
                        return None
                    entries, start, end = slice_info
                    ordered_ranges.append((end - start, field, expected))
                ordered_ranges.sort(key=lambda item: item[0])
                for _width, field, expected in ordered_ranges:
                    if candidate_scope is not None and not candidate_scope:
                        break
                    candidates = _range_candidates(
                        index, field, expected, candidate_scope
                    )
                    if candidates is None:
                        return None
                    candidate_scope = candidates
            if candidate_scope is not None:
                and_checks = [candidate_scope]
            checks.append(_intersect(and_checks))
        elif key == "$or":
            if not isinstance(value, list):
                return None
            union: set[str] = set()
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                candidates = _exact_node_candidates(index, child)
                if candidates is None:
                    return None
                union |= candidates
            checks.append(union)
        elif isinstance(key, str) and not key.startswith("$"):
            candidates = _exact_field_candidates(index, key, value)
            if candidates is None:
                return None
            checks.append(candidates)
        else:
            return None
    return _intersect(checks) if checks else None


def _field_candidates(index: PayloadIndex, field: str, expected: Any):
    if isinstance(expected, Mapping):
        operators = [
            key
            for key in expected
            if isinstance(key, str) and key.startswith("$")
        ]
        if operators:
            checks = []
            ranges = []
            for operator, operand in expected.items():
                if operator == "$eq":
                    posting = _posting(index, field, operand)
                    checks.append(set(posting) if posting else set())
                elif operator == "$in":
                    if not isinstance(operand, (list, tuple)):
                        return None
                    union: set[str] = set()
                    for item in operand:
                        posting = _posting(index, field, item)
                        if posting:
                            union.update(posting)
                    checks.append(union)
                elif operator == "$exists":
                    if not isinstance(operand, bool):
                        return None
                    if operand:
                        checks.append(set(index._exists.get(field, ())))
                    else:
                        checks.append(
                            index._keys - index._exists.get(field, set())
                        )
                elif operator == "$ne":
                    candidates = set(index._exists.get(field, ()))
                    posting = _posting(index, field, operand)
                    if posting:
                        candidates.difference_update(posting)
                    checks.append(candidates)
                elif operator == "$nin":
                    if not isinstance(operand, (list, tuple)):
                        return None
                    candidates = set(index._exists.get(field, ()))
                    for item in operand:
                        posting = _posting(index, field, item)
                        if posting:
                            candidates.difference_update(posting)
                    checks.append(candidates)
                elif operator in _RANGE_OPERATORS:
                    ranges.append((operator, operand))
                else:
                    return None
            if ranges:
                candidate_scope = _intersect(checks) if checks else None
                candidates = _range_candidates(
                    index, field, ranges, candidate_scope
                )
                if candidates is None:
                    return None
                return candidates
            return _intersect(checks) if checks else None
    posting = _posting(index, field, expected)
    return set(posting) if posting else set()


def _node_candidates(index: PayloadIndex, where: Mapping):
    checks = []
    for key, value in where.items():
        if key == "$and":
            if not isinstance(value, list):
                return None
            and_checks = []
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                child_candidates = _node_candidates(index, child)
                if child_candidates is not None:
                    and_checks.append(child_candidates)
            if not and_checks:
                return None
            checks.append(_intersect(and_checks))
        elif key == "$or":
            if not isinstance(value, list):
                return None
            union: set[str] = set()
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
    return _intersect(checks) if checks else None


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


# Returned when an ordered field cannot answer a min/max from the index.
EXTREME_UNKNOWN = object()


def ordered_extreme(index: PayloadIndex, field: str, highest: bool = False,
                    candidates=None):
    """Return a field's smallest or largest indexed value.

    ``None`` means there is no value to return: the field has no ordered
    entries, or no candidate key carries one. ``EXTREME_UNKNOWN`` means the
    index cannot answer it, so the caller must read the rows.
    """
    kinds = index._ordered.get(field)
    if not kinds or len(kinds) != 1:
        # Number and string values in one field compare by dialect affinity.
        return EXTREME_UNKNOWN
    entries = next(iter(kinds.values()))
    if not entries:
        return None
    if candidates is None:
        return entries[-1][0] if highest else entries[0][0]
    for value, key in (reversed(entries) if highest else entries):
        if key in candidates:
            return value
    return None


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


def _candidate_and_ne_count(where: Mapping, index: PayloadIndex):
    """Count a same-field ``$and`` of ``$ne`` tests without a key set."""
    if len(where) != 1:
        return None
    children = where.get("$and")
    if not isinstance(children, list) or not children:
        return None
    field = None
    excluded = []
    for child in children:
        if not isinstance(child, Mapping) or len(child) != 1:
            return None
        child_field, expected = next(iter(child.items()))
        if not isinstance(child_field, str) or child_field.startswith("$"):
            return None
        if field is None:
            field = child_field
        elif field != child_field:
            return None
        if not isinstance(expected, Mapping) or len(expected) != 1:
            return None
        operator, operand = next(iter(expected.items()))
        if operator != "$ne" or not _exact_scalar(operand):
            return None
        excluded.append(operand)
    exists = len(index._exists.get(field, ()))
    field_values = index._values.get(field)
    seen: set[Canonical] = set()
    total = 0
    for operand in excluded:
        encoded = canonical(operand)
        if encoded in seen:
            continue
        seen.add(encoded)
        posting = field_values.get(encoded) if field_values else None
        if posting:
            total += len(posting)
    return exists - total


def _candidate_or_count(where: Mapping, index: PayloadIndex):
    """Count simple disjoint ``$or`` unions without materializing keys."""
    if len(where) != 1:
        return None
    children = where.get("$or")
    if not isinstance(children, list) or not children:
        return None
    shapes = []
    for child in children:
        if not isinstance(child, Mapping) or len(child) != 1:
            return None
        field, expected = next(iter(child.items()))
        if not isinstance(field, str) or field.startswith("$"):
            return None
        shapes.append((field, expected))
    fields = {field for field, _expected in shapes}
    if len(fields) != 1:
        return None
    field = next(iter(fields))
    if len(shapes) == 2:
        kinds = []
        for _field, expected in shapes:
            if expected is None:
                kinds.append("null")
            elif (
                isinstance(expected, Mapping)
                and len(expected) == 1
                and expected.get("$exists") is False
            ):
                kinds.append("missing")
            else:
                kinds.append(None)
        if sorted(kind or "" for kind in kinds) == ["missing", "null"]:
            exists = len(index._exists.get(field, ()))
            posting = _posting(index, field, None)
            return (len(posting) if posting else 0) + (
                len(index._keys) - exists
            )
    if any(isinstance(expected, Mapping) for _field, expected in shapes):
        return None
    if not all(_exact_scalar(expected) for _field, expected in shapes):
        return None
    field_values = index._values.get(field)
    if field_values is None:
        return 0
    seen: set[Canonical] = set()
    total = 0
    for _field, expected in shapes:
        encoded = canonical(expected)
        if encoded in seen:
            continue
        seen.add(encoded)
        posting = field_values.get(encoded)
        if posting:
            total += len(posting)
    return total


def candidate_count(where: Mapping | None, index: PayloadIndex):
    """Count conservative candidates without building a candidate key set.

    Returns ``None`` for shapes this function cannot count exactly; callers
    fall back to :func:`candidate_keys` so estimates stay unchanged.
    """
    if not isinstance(where, Mapping):
        return None
    counted = _exact_node_count(index, where)
    if counted is not None:
        return counted
    counted = _candidate_and_ne_count(where, index)
    if counted is not None:
        return counted
    return _candidate_or_count(where, index)


def candidate_keys(where: Mapping | None, index: PayloadIndex):
    """Return a conservative candidate set, or ``None`` for a full scan."""
    if not isinstance(where, Mapping):
        return None
    return _node_candidates(index, where)


def exact_candidate_keys(where: Mapping | None, index: PayloadIndex):
    """Return the exact index matches, or ``None`` if the plan is conservative."""
    if not isinstance(where, Mapping):
        return None
    return _exact_node_candidates(index, where)


def exact_candidate_count(where: Mapping | None, index: PayloadIndex):
    """Return an exact index match count without materializing keys, or ``None``.

    Covers single-field shapes plus compound equality, one-range, and
    multi-field equality shapes; unsupported filters keep the fallback.
    """
    if not isinstance(where, Mapping):
        return None
    counted = _exact_node_count(index, where)
    if counted is not None:
        return counted
    counted = _exact_and_range_count(where, index, None, None)
    if counted is not None:
        return counted
    counted = _exact_and_ne_count(where, index, None, None)
    if counted is not None:
        return counted
    return _exact_compound_count(where, index, None, None)


def estimate_candidate_count(where: Mapping | None, index: PayloadIndex):
    """Bound a filter's match count without materializing key sets.

    A single field is counted exactly. ``$and`` takes the smallest child count,
    which bounds the intersection, and ``$or`` adds them, which bounds the
    union. The planner wants a cheap number for a plan estimate, not a key set.
    """
    if not isinstance(where, Mapping) or not where:
        return None
    return _estimate_node_count(index, where)


def _estimate_node_count(index: PayloadIndex, where: Mapping):
    if not isinstance(where, Mapping) or not where:
        return None
    if len(where) != 1:
        if not all(
            isinstance(key, str) and not key.startswith("$") for key in where
        ):
            return None
        counts = [
            _exact_field_count(index, key, value) for key, value in where.items()
        ]
        counts = [count for count in counts if count is not None]
        return min(counts) if counts else None
    key, value = next(iter(where.items()))
    if key == "$and":
        if not isinstance(value, list) or not value:
            return None
        counts = [_estimate_node_count(index, child) for child in value]
        if any(count is None for count in counts):
            return None
        return min(counts)
    if key == "$or":
        if not isinstance(value, list) or not value:
            return None
        counts = [_estimate_node_count(index, child) for child in value]
        if any(count is None for count in counts):
            return None
        return sum(counts)
    if isinstance(key, str) and not key.startswith("$"):
        return _exact_field_count(index, key, value)
    return None


def _exact_and_range_count(
    where: Mapping,
    index: PayloadIndex,
    low: str | None,
    high: str | None,
):
    """Count same-field ``$and`` range clauses from one ordered slice.

    Optional ``$ne`` clauses on the same field are subtracted from that slice
    without building a key set.
    """
    if len(where) != 1:
        return None
    children = where.get("$and")
    if not isinstance(children, list) or not children:
        return None
    flat = _flatten_exact_and(children)
    if flat is None:
        return None
    field = None
    bounds = []
    excluded = []
    for child in flat:
        if not isinstance(child, Mapping) or len(child) != 1:
            return None
        child_field, expected = next(iter(child.items()))
        if not isinstance(child_field, str) or child_field.startswith("$"):
            return None
        if field is None:
            field = child_field
        elif field != child_field:
            return None
        if not isinstance(expected, Mapping) or not expected:
            return None
        for operator, operand in expected.items():
            if not isinstance(operator, str):
                return None
            if operator in _RANGE_OPERATORS:
                bounds.append((operator, operand))
            elif operator == "$ne" and _exact_scalar(operand):
                excluded.append(operand)
            else:
                return None
    if not bounds:
        return None
    slice_info = _range_slice(index, field, bounds)
    if slice_info is None:
        return None
    entries, start, end = slice_info
    total = _ordered_count(entries, start, end, low, high)
    if not excluded or total == 0:
        return total
    range_operand = bounds[0][1]
    range_kind = (
        "number" if isinstance(range_operand, (int, float)) else "string"
    )
    seen = set()
    for operand in excluded:
        encoded = canonical(operand)
        if encoded in seen:
            continue
        seen.add(encoded)
        if isinstance(operand, str):
            if range_kind != "string":
                continue
        elif isinstance(operand, (int, float)):
            if range_kind != "number":
                continue
        else:
            # A numeric/string range never matches None or a boolean.
            continue
        lower = index.ordered_bounds(field, "$gte", operand)
        upper = index.ordered_bounds(field, "$lte", operand)
        if lower is None or upper is None:
            continue
        excluded_start = max(start, lower[0])
        excluded_end = min(end, upper[1])
        if excluded_end <= excluded_start:
            continue
        total -= _ordered_count(
            entries, excluded_start, excluded_end, low, high
        )
        if total <= 0:
            return 0
    return total


def _compound_constraints(where: Mapping):
    """Flatten one exact compound predicate into equality and range constraints.

    Returns ``(equalities, ranges)`` or ``None`` when any part is outside the
    exact equality-plus-one-range shape. Nested ``$and`` nodes are flattened;
    ``$or``, membership, ``$ne``, ``$exists``, and two range fields stay on the
    existing candidate-set fallback.
    """
    equalities = []
    ranges = {}

    def visit(node):
        if not isinstance(node, Mapping) or not node:
            return False
        for key, expected in node.items():
            if key == "$and":
                if not isinstance(expected, list) or not expected:
                    return False
                for child in expected:
                    if not visit(child):
                        return False
                continue
            if not isinstance(key, str) or key.startswith("$"):
                return False
            if not isinstance(expected, Mapping):
                if not _exact_scalar(expected):
                    return False
                equalities.append((key, expected))
                continue
            if not expected:
                return False
            if any(
                not isinstance(operator, str) or not operator.startswith("$")
                for operator in expected
            ):
                return False
            if all(operator in _RANGE_OPERATORS for operator in expected):
                ranges.setdefault(key, []).extend(expected.items())
                continue
            if len(expected) == 1 and "$eq" in expected:
                operand = expected["$eq"]
                if not _exact_scalar(operand):
                    return False
                equalities.append((key, operand))
                continue
            return False
        return True

    if not visit(where):
        return None
    return equalities, ranges


def _exact_compound_count(
    where: Mapping,
    index: PayloadIndex,
    low: str | None,
    high: str | None,
):
    """Count a compound exact predicate without building candidate key sets.

    Equality fields use their existing posting sets. With one range field, the
    ordered slice is walked directly and tested against the posting sets; the
    count never materializes a new key set. Equality-only compounds walk the
    smallest posting and test membership in the others. Key-range bounds and
    missing fields keep the exact single-field semantics.
    """
    constraints = _compound_constraints(where)
    if constraints is None:
        return None
    equalities, ranges = constraints
    if not equalities:
        return None
    if len(ranges) > 1:
        return None
    range_fields = set(ranges)
    equality_fields = {field for field, _operand in equalities}
    if range_fields & equality_fields:
        return None
    if len(range_fields | equality_fields) < 2:
        # Keep the historical single-field ``$and`` fallback contract.
        return None
    if low is not None or high is not None:
        # The bounded count caller has a cheap key-range fallback; walking an
        # ordered value slice with key checks was slower for narrow key ranges.
        return None

    postings = []
    seen_equalities = {}
    for field, operand in equalities:
        encoded = canonical(operand)
        previous = seen_equalities.get(field)
        if previous is not None:
            if previous != encoded:
                return 0
            continue
        seen_equalities[field] = encoded
        posting = _posting(index, field, operand)
        if not posting:
            return 0
        postings.append(posting)
    if not postings:
        return None

    postings.sort(key=len)
    smallest = postings[0]
    others = postings[1:]
    if not ranges:
        if len(postings) == 1:
            return len(smallest)
        total = 0
        for key in smallest:
            if all(key in posting for posting in others):
                total += 1
        return total

    field, bounds = next(iter(ranges.items()))
    slice_info = _range_slice(index, field, bounds)
    if slice_info is None:
        return None
    entries, start, end = slice_info
    if end <= start:
        return 0
    range_exists = index._exists.get(field)
    if (
        range_exists is not None
        and len(entries) == len(index._keys)
        and len(range_exists) == len(index._keys)
    ):
        slice_len = end - start
        complement_len = len(entries) - slice_len
        if complement_len and complement_len + len(smallest) < slice_len:
            # Every key is present and ordered on the range field, so counting
            # the narrow outside slices and subtracting is exact and cheaper.
            if len(postings) == 1:
                total = len(smallest)
                for _value, key in entries[:start]:
                    if key in smallest:
                        total -= 1
                for _value, key in entries[end:]:
                    if key in smallest:
                        total -= 1
                return total
            total = 0
            for key in smallest:
                if all(key in posting for posting in others):
                    total += 1
            for _value, key in entries[:start]:
                if key in smallest and all(
                    key in posting for posting in others
                ):
                    total -= 1
            for _value, key in entries[end:]:
                if key in smallest and all(
                    key in posting for posting in others
                ):
                    total -= 1
            return total
    total = 0
    if len(postings) == 1:
        for _value, key in entries[start:end]:
            if key in smallest:
                total += 1
        return total
    for _value, key in entries[start:end]:
        if key in smallest and all(key in posting for posting in others):
            total += 1
    return total


def _exact_and_ne_count(
    where: Mapping,
    index: PayloadIndex,
    low: str | None,
    high: str | None,
):
    """Count ``$and`` of ``$ne`` tests on one field without key sets."""
    if len(where) != 1:
        return None
    children = where.get("$and")
    if not isinstance(children, list) or not children:
        return None
    field = None
    excluded = []
    for child in children:
        if not isinstance(child, Mapping) or len(child) != 1:
            return None
        child_field, expected = next(iter(child.items()))
        if not isinstance(child_field, str) or child_field.startswith("$"):
            return None
        if field is None:
            field = child_field
        elif field != child_field:
            return None
        if not isinstance(expected, Mapping) or len(expected) != 1:
            return None
        operator, operand = next(iter(expected.items()))
        if operator != "$ne" or not _exact_scalar(operand):
            return None
        excluded.append(operand)
    field_values = index._values.get(field)
    exists = _posting_count(index._exists.get(field), low, high)
    seen: set[Canonical] = set()
    total = 0
    for operand in excluded:
        encoded = canonical(operand)
        if encoded in seen:
            continue
        seen.add(encoded)
        posting = field_values.get(encoded) if field_values else None
        if posting:
            total += _posting_count(posting, low, high)
    return exists - total


def _replace_sorted_entries(current, removed, added):
    """Remove and insert sorted entries in one copy pass.

    ``current``, ``removed``, and ``added`` are sorted by entry. Removals and
    additions are merged by entry order; each slice of ``current`` is copied
    once. Equal entries are removed before an insertion at the same position,
    matching the two-pass remove-then-add behaviour.
    """
    if not removed:
        return _add_sorted_entries(current, added)
    if not added:
        return _remove_sorted_entries(current, removed)
    kept = []
    extend = kept.extend
    append = kept.append
    pos_cur = 0
    pos_rem = 0
    pos_add = 0
    n = len(current)
    nr = len(removed)
    na = len(added)
    while pos_rem < nr or pos_add < na:
        if pos_add >= na or (
            pos_rem < nr and removed[pos_rem] <= added[pos_add]
        ):
            rem = removed[pos_rem]
            pos_rem += 1
            cut = bisect_left(current, rem, pos_cur)
            if cut > pos_cur:
                extend(current[pos_cur:cut])
            if cut < n and current[cut] == rem:
                pos_cur = cut + 1
                while pos_cur < n and current[pos_cur] == rem:
                    pos_cur += 1
            else:
                pos_cur = cut
        else:
            add = added[pos_add]
            pos_add += 1
            cut = bisect_left(current, add, pos_cur)
            if cut > pos_cur:
                extend(current[pos_cur:cut])
            append(add)
            pos_cur = cut
    if pos_cur < n:
        extend(current[pos_cur:])
    return kept


def _add_sorted_entries(current, changed):
    """Insert sorted ``changed`` entries into sorted ``current``.

    A small batch is spliced in at its bisection points, copying the runs
    between insertions as slices. Sorting ``current + changed`` compares every
    entry in the field, which made a hundred-row update sort the whole column.
    """
    m = len(changed)
    n = len(current)
    if m * 8 >= n:
        merged = current.copy()
        merged.extend(changed)
        merged.sort()
        return merged
    kept = []
    pos = 0
    for entry in changed:
        cut = bisect_left(current, entry, pos)
        if cut > pos:
            kept.extend(current[pos:cut])
        kept.append(entry)
        pos = cut
    if pos < n:
        kept.extend(current[pos:])
    return kept


def _remove_sorted_entries(current, changed):
    """Remove sorted ``changed`` entries from sorted ``current``.

    Both lists are sorted, so every removal is a bisection and the survivors
    are copied as whole slices at C speed. A per-element merge walked all of
    ``current`` in Python, which made one scattered row update cost a full
    pass over the field's entries.
    """
    if not changed:
        return current
    kept = []
    pos = 0
    n = len(current)
    for rem in changed:
        cut = bisect_left(current, rem, pos)
        if cut > pos:
            kept.extend(current[pos:cut])
        if cut < n and current[cut] == rem:
            # Match the merge's behaviour: every equal entry goes.
            pos = cut + 1
            while pos < n and current[pos] == rem:
                pos += 1
        else:
            pos = cut
    if pos < n:
        kept.extend(current[pos:])
    return kept


def exact_candidate_count_in_range(
    where: Mapping | None,
    index: PayloadIndex,
    low: str | None,
    high: str | None,
):
    """Count exact index matches with ``low <= key < high``, without keys.

    A ``None`` bound leaves that end open. Single-field exact plans,
    same-field ``$and`` range clauses (with optional ``$ne`` exclusions),
    ``$and`` chains of ``$ne`` tests on one field, and compound equality plus
    one range field are counted; conservative predicates return ``None``.
    """
    if not isinstance(where, Mapping):
        return None
    if low is not None and not isinstance(low, str):
        return None
    if high is not None and not isinstance(high, str):
        return None
    counted = _exact_node_count(index, where, low, high)
    if counted is not None:
        return counted
    counted = _exact_and_range_count(where, index, low, high)
    if counted is not None:
        return counted
    counted = _exact_and_ne_count(where, index, low, high)
    if counted is not None:
        return counted
    return _exact_compound_count(where, index, low, high)


def _empty_ids() -> np.ndarray:
    return np.empty(0, dtype=np.int64)


def _ids_from_keys(keys, key_to_id: Mapping[str, int]) -> np.ndarray:
    count = len(keys)
    if not count:
        return _empty_ids()
    return np.fromiter(
        (key_to_id[key] for key in keys), dtype=np.int64, count=count
    )


def _sorted_unique_ids(ids: np.ndarray, total: int) -> np.ndarray:
    """Return sorted unique row ids, using a mask for wide postings."""
    if not len(ids):
        return _empty_ids()
    if len(ids) * 4 < total:
        return np.sort(ids)
    mask = np.zeros(total, dtype=bool)
    mask[ids] = True
    return np.flatnonzero(mask)


def _posting_ids(posting, key_to_id: Mapping[str, int], total: int) -> np.ndarray:
    if not posting:
        return _empty_ids()
    return _sorted_unique_ids(_ids_from_keys(posting, key_to_id), total)


def _ordered_slice_ids(
    entries,
    start: int,
    end: int,
    key_to_id: Mapping[str, int],
    total: int,
) -> np.ndarray:
    if end <= start:
        return _empty_ids()
    ids = np.fromiter(
        (key_to_id[entries[position][1]] for position in range(start, end)),
        dtype=np.int64,
        count=end - start,
    )
    return _sorted_unique_ids(ids, total)


def _union_id_arrays(arrays, total: int) -> np.ndarray:
    arrays = [array for array in arrays if len(array)]
    if not arrays:
        return _empty_ids()
    if len(arrays) == 1:
        return arrays[0]
    combined = sum(len(array) for array in arrays)
    if combined * 4 < total:
        return np.unique(np.concatenate(arrays)).astype(np.int64, copy=False)
    mask = np.zeros(total, dtype=bool)
    for array in arrays:
        mask[array] = True
    return np.flatnonzero(mask)


def _intersect_id_arrays(arrays, total: int) -> np.ndarray:
    arrays = [array for array in arrays if array is not None]
    if not arrays:
        return _empty_ids()
    if any(not len(array) for array in arrays):
        return _empty_ids()
    if len(arrays) == 1:
        return arrays[0]
    arrays.sort(key=len)
    result = arrays[0]
    for array in arrays[1:]:
        if len(result) * 4 < total:
            keep = np.isin(result, array, assume_unique=True)
            result = result[keep]
        else:
            mask = np.zeros(total, dtype=bool)
            mask[array] = True
            result = result[mask[result]]
        if not len(result):
            return _empty_ids()
    return result


def _exact_field_ids(
    index: PayloadIndex,
    field: str,
    expected: Any,
    key_to_id: Mapping[str, int],
    total: int,
):
    if not isinstance(expected, Mapping):
        if not _exact_scalar(expected):
            return None
        return _posting_ids(
            _posting(index, field, expected), key_to_id, total
        )
    operators = [
        key for key in expected if isinstance(key, str) and key.startswith("$")
    ]
    if not operators or len(operators) != len(expected):
        return None
    checks = []
    for operator, operand in expected.items():
        if operator == "$exists":
            if not isinstance(operand, bool):
                return None
            exists = index._exists.get(field)
            exists_len = len(exists) if exists is not None else 0
            if operand:
                if exists_len == total and len(index._keys) == total:
                    checks.append(np.arange(total, dtype=np.int64))
                else:
                    checks.append(_posting_ids(exists, key_to_id, total))
            else:
                if len(index._keys) != total:
                    return None
                if exists_len == total:
                    checks.append(_empty_ids())
                else:
                    mask = np.ones(total, dtype=bool)
                    if exists:
                        mask[_ids_from_keys(exists, key_to_id)] = False
                    checks.append(np.flatnonzero(mask))
            continue
        if operator in {"$eq", "$ne"}:
            if not _exact_scalar(operand):
                return None
            posting = _posting(index, field, operand)
            if operator == "$eq":
                checks.append(_posting_ids(posting, key_to_id, total))
                continue
            exists = index._exists.get(field)
            exists_len = len(exists) if exists is not None else 0
            if exists_len == total and len(index._keys) == total:
                mask = np.ones(total, dtype=bool)
            else:
                mask = np.zeros(total, dtype=bool)
                if exists:
                    mask[_ids_from_keys(exists, key_to_id)] = True
            if posting:
                mask[_ids_from_keys(posting, key_to_id)] = False
            checks.append(np.flatnonzero(mask))
            continue
        if operator in {"$in", "$nin"}:
            if not isinstance(operand, (list, tuple)):
                return None
            if not all(_exact_scalar(item) for item in operand):
                return None
            seen: set[Canonical] = set()
            postings = []
            for item in operand:
                encoded = canonical(item)
                if encoded in seen:
                    continue
                seen.add(encoded)
                posting = _posting(index, field, item)
                if posting:
                    postings.append(posting)
            exists = index._exists.get(field)
            exists_len = len(exists) if exists is not None else 0
            exists_all = exists_len == total and len(index._keys) == total
            if operator == "$in":
                if not postings:
                    checks.append(_empty_ids())
                else:
                    mask = np.zeros(total, dtype=bool)
                    for posting in postings:
                        mask[_ids_from_keys(posting, key_to_id)] = True
                    checks.append(np.flatnonzero(mask))
            else:
                if exists_all:
                    mask = np.ones(total, dtype=bool)
                else:
                    mask = np.zeros(total, dtype=bool)
                    if exists:
                        mask[_ids_from_keys(exists, key_to_id)] = True
                for posting in postings:
                    mask[_ids_from_keys(posting, key_to_id)] = False
                checks.append(np.flatnonzero(mask))
            continue
        if operator in {"$gt", "$gte", "$lt", "$lte"}:
            if isinstance(operand, bool) or not isinstance(
                operand, (int, float, str)
            ):
                return None
            if isinstance(operand, float) and math.isnan(operand):
                return None
            bounds = index.ordered_bounds(field, operator, operand)
            if bounds is None:
                return None
            start, end = bounds
            kind = "number" if isinstance(operand, (int, float)) else "string"
            entries = index._ordered.get(field, {}).get(kind, [])
            checks.append(
                _ordered_slice_ids(entries, start, end, key_to_id, total)
            )
            continue
        return None
    if not checks:
        return None
    return _intersect_id_arrays(checks, total)


def exact_candidate_ids(
    where: Mapping | None,
    index: PayloadIndex,
    key_to_id: Mapping[str, int],
):
    """Return exact matches as sorted row ids, without key-string sets.

    The shape rules match :func:`exact_candidate_keys`. Any shape that the
    key-set path cannot prove exact returns ``None`` so the caller keeps the
    existing payload-plan path. ``key_to_id`` maps each indexed store key to
    its current row id.
    """
    if not isinstance(where, Mapping):
        return None
    total = len(key_to_id)
    checks = []
    for key, value in where.items():
        if key == "$and":
            if not isinstance(value, list) or not value:
                return None
            child_checks = []
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                child_ids = exact_candidate_ids(child, index, key_to_id)
                if child_ids is None:
                    return None
                child_checks.append(child_ids)
            checks.append(_intersect_id_arrays(child_checks, total))
        elif key == "$or":
            if not isinstance(value, list):
                return None
            child_checks = []
            for child in value:
                if not isinstance(child, Mapping):
                    return None
                child_ids = exact_candidate_ids(child, index, key_to_id)
                if child_ids is None:
                    return None
                child_checks.append(child_ids)
            checks.append(_union_id_arrays(child_checks, total))
        elif isinstance(key, str) and not key.startswith("$"):
            ids = _exact_field_ids(
                index, key, value, key_to_id, total
            )
            if ids is None:
                return None
            checks.append(ids)
        else:
            return None
    if not checks:
        return None
    return _intersect_id_arrays(checks, total)
