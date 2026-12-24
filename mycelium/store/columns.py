"""Column views over stored payloads, built once per store revision.

A grouped aggregate that reads three payload fields per row pays a dict lookup,
a numeric coercion, and an interpreter step for every row. On a table whose
payloads already sit in memory that per-row cost is most of the query, while
the same work as array operations is a few milliseconds.

These views are not authoritative and never replace the row path: a payload
key spelled two ways, a value that is not a scalar, or a row budget overrun
makes the view report ``None`` and the caller falls back. Every view is rebuilt
from ``store.revision``, so a write drops all of them.
"""

from __future__ import annotations

import numpy as np

_MISSING = object()


def _resolve_spelling(field: str, spellings) -> str | None:
    """Return the one stored spelling of ``field``, or None when ambiguous."""
    lower = field.lower()
    found = [key for key in spellings if str(key).lower() == lower]
    if len(found) != 1:
        return None
    return found[0]


class PayloadColumns:
    """Lazy NumPy views over the store's payload list, keyed by revision."""

    ROW_BUDGET = 4_000_000

    def __init__(self, store) -> None:
        self._store = store
        self._revision = None
        self._numeric: dict[str, tuple[np.ndarray, bool] | None] = {}
        self._coded: dict[str, tuple[np.ndarray, tuple] | None] = {}
        self._key_coded: dict[tuple, tuple[np.ndarray, tuple] | None] = {}
        self._masks: dict[tuple, np.ndarray] = {}
        self._ranks: np.ndarray | None = None
        self._spellings: set | None = None

    def _sync(self) -> None:
        compact = getattr(self._store, "_compact_deleted", None)
        if compact is not None:
            compact()
        revision = self._store.revision
        if revision != self._revision:
            self._numeric.clear()
            self._coded.clear()
            self._key_coded.clear()
            self._masks.clear()
            self._ranks = None
            self._spellings = None
            self._revision = revision

    @property
    def size(self) -> int:
        return len(self._store._key_to_id)

    @property
    def over_budget(self) -> bool:
        return self.size > self.ROW_BUDGET

    def table_mask(self, prefix: str | None, separator: str = "\x1f"):
        """Boolean mask of the ids that belong to one table's keys."""
        self._sync()
        cache_key = (prefix or "", separator)
        cached = self._masks.get(cache_key)
        if cached is not None:
            return cached
        keys = self._store._keys
        if prefix:
            mask = np.fromiter(
                (key.startswith(prefix) for key in keys), bool, len(keys)
            )
        else:
            mask = np.fromiter(
                (separator not in key for key in keys), bool, len(keys)
            )
        self._masks[cache_key] = mask
        return mask

    def _payload_keys(self) -> set:
        """Return every payload key spelling, cached until the next write."""
        self._sync()
        if self._spellings is None:
            keys: set = set()
            for payload in self._store._payloads:
                if isinstance(payload, dict):
                    keys.update(payload)
            self._spellings = keys
        return self._spellings

    def ensure(self, numeric_fields=(), coded_fields=()) -> None:
        """Build the requested views in one pass over the payloads.

        A field is asked for as numbers, as codes, or both. Building one field
        at a time costs a loop over every payload per field, which is the whole
        cost of a cold aggregate; this walks the payloads once and fills every
        requested view.

        A numeric view needs nothing but the value, so it fails fast on the
        first value that is not an int or a float. A coded view keeps a value
        to code map, which is worth building for a grouping key, an equality
        filter, or a text column.
        """
        self._sync()
        numeric_wanted = [
            field
            for field in dict.fromkeys(numeric_fields)
            if field not in self._numeric
        ]
        coded_wanted = [
            field
            for field in dict.fromkeys(coded_fields)
            if field not in self._coded
        ]
        if not numeric_wanted and not coded_wanted:
            return
        payloads = self._store._payloads
        if self.over_budget:
            for field in numeric_wanted:
                self._numeric[field] = None
            for field in coded_wanted:
                self._coded[field] = None
            return
        spellings = self._payload_keys()
        numeric_state: dict[str, list] = {}
        coded_state: dict[str, list] = {}
        for field in numeric_wanted:
            resolved = _resolve_spelling(field, spellings)
            if resolved is None:
                self._numeric[field] = None
                continue
            numeric_state[field] = [
                resolved,
                np.full(len(payloads), np.nan, dtype=np.float64),
                True,
            ]
        for field in coded_wanted:
            resolved = _resolve_spelling(field, spellings)
            if resolved is None:
                self._coded[field] = None
                continue
            coded_state[field] = [
                resolved,
                {},
                [],
                np.full(len(payloads), -1, dtype=np.int32),
            ]
        numeric_failed: set[str] = set()
        coded_failed: set[str] = set()
        for index, payload in enumerate(payloads):
            if not isinstance(payload, dict):
                continue
            for field, entry in numeric_state.items():
                if field in numeric_failed:
                    continue
                value = payload.get(entry[0])
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    numeric_failed.add(field)
                    continue
                entry[1][index] = value
                if not isinstance(value, int):
                    entry[2] = False
            for field, entry in coded_state.items():
                if field in coded_failed:
                    continue
                value = payload.get(entry[0])
                if value is None:
                    continue
                if isinstance(value, bool) or not isinstance(
                    value, (int, float, str)
                ):
                    coded_failed.add(field)
                    continue
                seen, uniques, codes = entry[1], entry[2], entry[3]
                code = seen.get(value)
                if code is None:
                    code = len(uniques)
                    seen[value] = code
                    uniques.append(value)
                codes[index] = code
        for field, entry in numeric_state.items():
            self._numeric[field] = (
                None if field in numeric_failed else (entry[1], entry[2])
            )
        for field, entry in coded_state.items():
            self._coded[field] = (
                None if field in coded_failed else (entry[3], tuple(entry[2]))
            )

    def numeric(self, field: str):
        """Return ``(values, all_int)`` for a numeric field, or None.

        ``values`` is float64 with NaN for a missing or null value. A column
        holding anything but ints and floats reports None, because the row path
        coerces such a value per dialect.
        """
        self._sync()
        cached = self._numeric.get(field, _MISSING)
        if cached is not _MISSING:
            return cached
        self.ensure(numeric_fields=[field])
        return self._numeric.get(field)

    def coded(self, field: str):
        """Return ``(codes, uniques)`` for a scalar field, or None.

        ``codes`` is int32 with -1 for a missing or null value; ``uniques[i]``
        is the stored value for code ``i``.
        """
        self._sync()
        cached = self._coded.get(field, _MISSING)
        if cached is not _MISSING:
            return cached
        self.ensure(coded_fields=[field])
        return self._coded.get(field)

    def key_coded(self, prefix: str | None, integer: bool = False):
        """Return ``(codes, uniques)`` for a table's storage keys, or None.

        A declared table keeps its key column out of the payload, so a join or
        a group by that column cannot read it from a payload view. The keys are
        already in memory under one table prefix, which is all a code needs. A
        composite key, or a non-integer key asked for as an integer, reports
        None and the caller falls back.
        """
        self._sync()
        cache_key = ("key", prefix or "", bool(integer))
        cached = self._key_coded.get(cache_key, _MISSING)
        if cached is not _MISSING:
            return cached
        values: list = []
        for key in self._store._keys:
            if prefix:
                if not key.startswith(prefix):
                    values.append(None)
                    continue
                value = key[len(prefix):]
            else:
                value = key
            if "\x1e" in value:
                self._key_coded[cache_key] = None
                return None
            if integer:
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    values.append(None)
                    continue
            values.append(value)
        codes = np.full(len(values), -1, dtype=np.int32)
        seen: dict = {}
        uniques: list = []
        for index, value in enumerate(values):
            if value is None:
                continue
            code = seen.get(value)
            if code is None:
                code = len(uniques)
                seen[value] = code
                uniques.append(value)
            codes[index] = code
        result = (codes, tuple(uniques))
        self._key_coded[cache_key] = result
        return result

    def key_ranks(self) -> np.ndarray:
        """Return each id's position in the store's key order."""
        self._sync()
        if self._ranks is None:
            ordered = self._store.ordered_keys()
            index_of = self._store._key_to_id
            ranks = np.empty(len(ordered), dtype=np.int64)
            for position, key in enumerate(ordered):
                ranks[index_of[key]] = position
            self._ranks = ranks
        return self._ranks
