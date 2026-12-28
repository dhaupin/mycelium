"""Explicit write transactions with staged reads.

A transaction collects puts and deletes, makes staged values visible to its own
reads, and commits them as one ``write_batch`` WAL frame. Rollback discards the
staged operations. It does not provide isolation from another writer or a
reader outside the transaction; Mycelium still has one writer.
"""

from __future__ import annotations

import heapq
import time

import numpy as np

from .filters import compile_where
from .jsonutil import clone_payload
from .search_budget import BudgetedSearch, SearchBudget, SearchExplain
from .store.kv import Match


def _exact_distances(matrix: np.ndarray, query: np.ndarray, squared: bool) -> np.ndarray:
    if not len(matrix):
        return np.empty(0, dtype=float)
    if squared:
        return np.sum((matrix - query[None, :]) ** 2, axis=1)
    return np.linalg.norm(matrix - query, axis=1)


def _top_indices(keys, distances: np.ndarray, k: int) -> list[int]:
    """Return the exact ``k`` best positions ordered by ``(distance, key)``."""
    count = len(keys)
    if not count:
        return []
    if k >= count:
        return sorted(
            range(count),
            key=lambda index: (float(distances[index]), keys[index]),
        )
    threshold = np.partition(distances, k - 1)[k - 1]
    below = np.flatnonzero(distances < threshold).tolist()
    below.sort(key=lambda index: (float(distances[index]), keys[index]))
    remaining = k - len(below)
    if remaining > 0:
        equal = np.flatnonzero(distances == threshold)
        if len(equal) > remaining:
            chosen = heapq.nsmallest(
                remaining, equal.tolist(), key=keys.__getitem__
            )
        else:
            chosen = equal.tolist()
            chosen.sort(key=keys.__getitem__)
        below.extend(chosen)
    return below


class _TransactionStore:
    """Planner-facing store metadata; transactions always scan exact rows."""

    def __init__(self, store):
        self._store = store

    @property
    def index_name(self) -> str:
        return "flat"

    def payload_candidates(self, where):
        return None

    def payload_candidate_count(self, where):
        return None

    def payload_columns(self):
        """Column views read committed payloads, so a transaction has none."""
        return None

    def __getattr__(self, name):
        return getattr(self._store, name)


class Transaction:
    def __init__(self, db):
        self.db = db
        self._operations = {}
        self._savepoints: list[tuple[str, dict]] = []
        self._closed = False
        self._revision = 0
        self._all_puts = True
        self._key_checker_cache = None
        self._store_view = _TransactionStore(db.store)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def path(self):
        return self.db.path

    @property
    def store(self):
        return self._store_view

    @property
    def readonly(self) -> bool:
        return self.db.readonly

    @property
    def dim(self) -> int:
        return self.db.dim

    @property
    def scanned(self) -> str:
        return "vectors"

    def _check_open(self):
        if self._closed:
            raise RuntimeError("transaction is closed")
        self.db._check_open()

    def _prepare_put(self, key: str, vector, payload=None):
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        array = self.db.store._vector(vector, learn_dtype=False, copy=True)
        owned_payload = clone_payload(payload, f"payload for {key!r}")
        return array, owned_payload

    def _clone_operations(self, operations):
        cloned = {}
        for key, operation in operations.items():
            if operation[0] == "put":
                item = (
                    "put",
                    operation[1].copy(),
                    clone_payload(operation[2], f"payload for {key!r}"),
                )
                if len(operation) > 3:
                    item = item + (operation[3],)
                cloned[key] = item
            else:
                cloned[key] = ("delete",)
        return cloned

    @staticmethod
    def _changed_hint(changed):
        return None if changed is None else tuple(changed)

    def _stage_owned_many(self, rows, changed=None) -> None:
        """Stage ``(key, vector, payload[, changed])`` rows the caller owns.

        ``changed`` names the payload fields the caller assigned for every row
        that does not carry its own hint as the fourth tuple item. The payload
        index uses it to skip diffing untouched fields at commit.
        """
        operations = self._operations
        uniform = self._changed_hint(changed)
        staged = False
        if uniform is None:
            for row in rows:
                if len(row) == 4:
                    key, vector, payload, row_changed = row
                    hint = self._changed_hint(row_changed)
                    operations[key] = (
                        ("put", vector, payload)
                        if hint is None
                        else ("put", vector, payload, hint)
                    )
                else:
                    key, vector, payload = row
                    operations[key] = ("put", vector, payload)
                staged = True
        else:
            for row in rows:
                if len(row) == 4:
                    key, vector, payload, row_changed = row
                    hint = self._changed_hint(row_changed)
                else:
                    key, vector, payload = row
                    hint = uniform
                operations[key] = (
                    ("put", vector, payload)
                    if hint is None
                    else ("put", vector, payload, hint)
                )
                staged = True
        if staged:
            self._revision += 1

    def _record_put(self, key: str, vector, payload, changed=None) -> None:
        if changed is None:
            self._operations[key] = ("put", vector, payload)
        else:
            self._operations[key] = ("put", vector, payload, tuple(changed))
        self._revision += 1

    def _stage_owned(self, key: str, vector, payload=None, changed=None) -> None:
        """Stage a row the caller owns and will not touch again.

        The SQL executor builds the key, the vector, and the payload for a row
        and drops its references immediately, so cloning them here would copy
        data nobody else can reach. Everything else goes through ``put``, which
        keeps the ownership guarantee. ``changed`` is an optional hint naming
        the payload fields the caller assigned.
        """
        operations = self._operations
        if changed is None:
            operations[key] = ("put", vector, payload)
        else:
            operations[key] = ("put", vector, payload, tuple(changed))
        self._revision += 1

    def put(self, key: str, vector, payload=None) -> "Transaction":
        self._check_open()
        array, owned_payload = self._prepare_put(key, vector, payload)
        self._record_put(key, array, owned_payload)
        return self

    def put_many(self, keys, vectors, payloads=None, changed=None) -> "Transaction":
        self._check_open()
        key_list = list(keys)
        vector_list = list(vectors)
        if len(key_list) != len(vector_list):
            raise ValueError("keys must match the number of vectors")
        if payloads is None:
            payload_list = [None] * len(key_list)
        else:
            payload_list = list(payloads)
            if len(payload_list) != len(key_list):
                raise ValueError("payloads must match the number of vectors")
        hint = self._changed_hint(changed)
        prepared = []
        # Validate the whole batch before changing staged state.
        for key, vector, payload in zip(key_list, vector_list, payload_list):
            array, owned_payload = self._prepare_put(key, vector, payload)
            prepared.append((key, array, owned_payload))
        for key, array, owned_payload in prepared:
            self._operations[key] = (
                ("put", array, owned_payload)
                if hint is None
                else ("put", array, owned_payload, hint)
            )
        if prepared:
            self._revision += 1
        return self

    def delete(self, key: str) -> "Transaction":
        self._check_open()
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        self._operations[key] = ("delete",)
        self._all_puts = False
        self._revision += 1
        return self

    def delete_many(self, keys) -> "Transaction":
        self.delete_many_count(keys)
        return self

    def delete_many_count(self, keys) -> int:
        self._check_open()
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        deleted = 0
        seen = set()
        for key in keys:
            if not isinstance(key, str):
                raise TypeError("keys must be strings")
            if key in seen:
                continue
            seen.add(key)
            if key in self:
                deleted += 1
            self._operations[key] = ("delete",)
        if seen:
            self._all_puts = False
            self._revision += 1
        return deleted

    def __contains__(self, key: str) -> bool:
        self._check_open()
        operation = self._operations.get(key)
        if operation is not None:
            return operation[0] == "put"
        return key in self.db

    def key_checker(self):
        """Return a ``key -> bool`` check for one write batch.

        Staged operations stay live, so a row staged by an earlier statement is
        seen, and a staged delete still reports the key absent.
        """
        self._check_open()
        operations = self._operations
        committed = self.db.store.key_membership()
        cached = self._key_checker_cache
        if cached is not None and cached[0] is operations and cached[1] is committed:
            return cached[2]

        def check(key: str) -> bool:
            operation = operations.get(key)
            if operation is not None:
                return operation[0] == "put"
            return key in committed

        self._key_checker_cache = (operations, committed, check)
        return check

    def __len__(self) -> int:
        self._check_open()
        count = len(self.db)
        for key, operation in self._operations.items():
            exists = key in self.db
            if operation[0] == "put" and not exists:
                count += 1
            elif operation[0] == "delete" and exists:
                count -= 1
        return count

    def get(self, key: str):
        self._check_open()
        operation = self._operations.get(key)
        if operation is not None:
            if operation[0] == "delete":
                raise KeyError(key)
            return operation[1].copy(), clone_payload(
                operation[2], f"payload for {key!r}"
            )
        return self.db.get(key)

    def _get_ref(self, key: str):
        """Internal point read; staged or stored payload is a reference."""
        self._check_open()
        operation = self._operations.get(key)
        if operation is not None:
            if operation[0] == "delete":
                raise KeyError(key)
            return operation[1].copy(), operation[2]
        reader = getattr(self.db, "_get_ref", None)
        if reader is not None:
            return reader(key)
        return self.db.get(key)

    def _payload_ref(self, key: str):
        """Internal point payload; staged or stored payload is a reference."""
        self._check_open()
        operation = self._operations.get(key)
        if operation is not None:
            if operation[0] == "delete":
                raise KeyError(key)
            return operation[2]
        reader = getattr(self.db, "_payload_ref", None)
        if reader is not None:
            return reader(key)
        return self.db.get(key)[1]

    def _get_many_refs(self, keys):
        """Internal batch read; staged or stored payloads are references."""
        self._check_open()
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        key_list = list(keys)
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        from .db import GetItem

        items = []
        reader = getattr(self.db, "_get_ref", None)
        for key in key_list:
            operation = self._operations.get(key)
            if operation is not None:
                if operation[0] == "delete":
                    items.append(
                        GetItem(key=key, vector=None, payload=None, found=False)
                    )
                else:
                    items.append(
                        GetItem(
                            key=key,
                            vector=operation[1].copy(),
                            payload=operation[2],
                            found=True,
                        )
                    )
                continue
            try:
                vector, payload = (
                    reader(key) if reader is not None else self.db.get(key)
                )
            except KeyError:
                items.append(
                    GetItem(key=key, vector=None, payload=None, found=False)
                )
            else:
                items.append(
                    GetItem(key=key, vector=vector, payload=payload, found=True)
                )
        return items

    def _records_refs(self):
        reader = getattr(self.db, "_scan_ref_page", None)
        if reader is not None:
            page = reader(limit=max(1, len(self.db)), include_vectors=True)
        else:
            page = self.db.scan(
                limit=max(1, len(self.db)), include_vectors=True
            )
        for item in page.items:
            operation = self._operations.get(item.key)
            if operation is None:
                yield item.key, item.vector, item.payload
            elif operation[0] == "put":
                yield item.key, operation[1], operation[2]
        for key, operation in self._operations.items():
            if operation[0] == "put" and key not in self.db:
                yield key, operation[1], operation[2]

    def _records(self):
        for key, vector, payload in self._records_refs():
            yield key, vector, clone_payload(payload, f"payload for {key!r}")

    def scan(
        self,
        prefix: str | None = None,
        where=None,
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
        reverse: bool = False,
        include_vectors: bool = False,
        start: str | None = None,
        end: str | None = None,
    ):
        return self._scan(
            prefix=prefix,
            where=where,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
            owned=True,
        )

    def _scan_ref_page(
        self,
        prefix: str | None = None,
        where=None,
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
        reverse: bool = False,
        include_vectors: bool = False,
        start: str | None = None,
        end: str | None = None,
    ):
        """Internal scan page; payloads are references, not copies."""
        return self._scan(
            prefix=prefix,
            where=where,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
            owned=False,
        )

    def _fast_scan_page(
        self,
        *,
        prefix: str | None,
        where,
        predicate,
        limit: int,
        after: str | None,
        before: str | None,
        reverse: bool,
        include_vectors: bool,
        start: str | None,
        end: str | None,
        owned: bool,
    ):
        """Serve a transaction scan from exact base candidates and overlay.

        Returns ``None`` when the base store has no exact internal arrays or
        the loaded payload index cannot answer ``where`` exactly; the caller
        then keeps the exact full-row fallback. Base candidates and staged puts
        are merged by key before cursors, the compiled predicate, and the page
        limit are applied, so staged deletes, replacements, and new keys keep
        their overlay order without loading vectors for rows that are not in
        the page.
        """
        from .db import ScanItem, ScanPage, _key_range

        store = self._exact_store()
        if store is None:
            return None
        operations = self._operations

        def keep(key: str) -> bool:
            if prefix is not None and not key.startswith(prefix):
                return False
            if start is not None and key < start:
                return False
            if end is not None and key >= end:
                return False
            if after is not None and (key >= after if reverse else key <= after):
                return False
            if before is not None and key >= before:
                return False
            return True

        staged_by_key = None
        if predicate is None:
            ordered = getattr(store, "ordered_keys", None)
            keys = ordered() if callable(ordered) else sorted(store._key_to_id)
            if not isinstance(keys, list):
                keys = list(keys)
            lo, hi = _key_range(
                keys,
                prefix=prefix,
                start=start,
                end=end,
                after=after,
                before=before,
                reverse=reverse,
            )
            staged = self._staged_candidates(None) if operations else []
            if not operations:
                # The cached ordered key list is already sorted; a page is a
                # direct slice, not a copy and re-sort of every live key.
                has_more = hi - lo > limit
                if reverse:
                    page_keys = list(reversed(keys[max(lo, hi - limit) : hi]))
                else:
                    page_keys = keys[lo : min(hi, lo + limit)]
                next_after = page_keys[-1] if has_more and page_keys else None
            else:
                if staged:
                    staged_by_key = {
                        key: (vector, payload)
                        for key, vector, payload in staged
                    }
                staged_keys = (
                    [key for key in staged_by_key if keep(key)]
                    if staged_by_key
                    else []
                )
                staged_keys.sort(reverse=reverse)

                def merged_keys():
                    base_index = hi - 1 if reverse else lo
                    stage_index = 0
                    stage_count = len(staged_keys)
                    while True:
                        if reverse:
                            while base_index >= lo and keys[base_index] in operations:
                                base_index -= 1
                            base_key = keys[base_index] if base_index >= lo else None
                            staged_key = (
                                staged_keys[stage_index]
                                if stage_index < stage_count
                                else None
                            )
                            if base_key is None and staged_key is None:
                                return
                            if staged_key is None or (
                                base_key is not None and base_key >= staged_key
                            ):
                                yield base_key
                                base_index -= 1
                            else:
                                yield staged_key
                                stage_index += 1
                        else:
                            while base_index < hi and keys[base_index] in operations:
                                base_index += 1
                            base_key = keys[base_index] if base_index < hi else None
                            staged_key = (
                                staged_keys[stage_index]
                                if stage_index < stage_count
                                else None
                            )
                            if base_key is None and staged_key is None:
                                return
                            if staged_key is None or (
                                base_key is not None and base_key <= staged_key
                            ):
                                yield base_key
                                base_index += 1
                            else:
                                yield staged_key
                                stage_index += 1

                picked = []
                for key in merged_keys():
                    picked.append(key)
                    if len(picked) > limit:
                        break
                has_more = len(picked) > limit
                page_keys = picked[:limit]
                next_after = page_keys[-1] if has_more and page_keys else None
        else:
            base_ids = self._indexed_candidate_indices(store, where)
            if base_ids is None:
                return None
            staged = self._staged_candidates(predicate) if operations else []
            if staged:
                staged_by_key = {
                    key: (vector, payload)
                    for key, vector, payload in staged
                }
            keys = [store._keys[index] for index in base_ids]
            if staged_by_key:
                keys.extend(staged_by_key)
            if any(
                value is not None
                for value in (prefix, start, end, after, before)
            ):
                keys = [key for key in keys if keep(key)]
            want = limit + 1
            if want * 32 < len(keys):
                # A tiny page from a large exact candidate set is cheaper as a
                # bounded selection than as a full C sort of every key;
                # heapq returns the picks already in the requested order.
                pick = heapq.nlargest if reverse else heapq.nsmallest
                picked = pick(want, keys)
            else:
                keys.sort(reverse=reverse)
                picked = keys[:want]
            has_more = len(picked) > limit
            page_keys = picked[:limit]
            next_after = page_keys[-1] if has_more and page_keys else None

        items = []
        for key in page_keys:
            staged_item = (
                staged_by_key.get(key)
                if staged_by_key is not None
                else None
            )
            if staged_item is None:
                payload = store._payloads[store._key_to_id[key]]
                vector = (
                    store.vector_for_key(key)
                    if include_vectors
                    else None
                )
            else:
                vector, payload = staged_item
            items.append(
                ScanItem(
                    key=key,
                    payload=(
                        clone_payload(payload, f"payload for {key!r}")
                        if owned
                        else payload
                    ),
                    vector=(
                        np.asarray(vector, dtype=float).copy()
                        if include_vectors
                        else None
                    ),
                )
            )
        return ScanPage(
            items=items,
            next_after=next_after,
            has_more=has_more,
        )

    def _scan(
        self,
        *,
        prefix: str | None,
        where,
        limit: int,
        after: str | None,
        before: str | None,
        reverse: bool,
        include_vectors: bool,
        start: str | None,
        end: str | None,
        owned: bool,
    ):
        self._check_open()
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
            ("start", start),
            ("end", end),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None")
        predicate = compile_where(where)
        fast = self._fast_scan_page(
            prefix=prefix,
            where=where,
            predicate=predicate,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
            owned=owned,
        )
        if fast is not None:
            return fast
        records = {
            key: (vector, payload)
            for key, vector, payload in self._records_refs()
        }

        def keep(key: str) -> bool:
            if prefix is not None and not key.startswith(prefix):
                return False
            if start is not None and key < start:
                return False
            if end is not None and key >= end:
                return False
            if after is not None and (key >= after if reverse else key <= after):
                return False
            if before is not None and key >= before:
                return False
            return True

        keys = sorted((key for key in records if keep(key)), reverse=reverse)
        if predicate is not None:
            keys = [key for key in keys if predicate(records[key][1])]
        page_keys = keys[:limit]
        from .db import ScanItem, ScanPage

        items = [
            ScanItem(
                key=key,
                payload=(
                    clone_payload(
                        records[key][1], f"payload for {key!r}"
                    )
                    if owned
                    else records[key][1]
                ),
                vector=(
                    np.asarray(records[key][0], dtype=float).copy()
                    if include_vectors
                    else None
                ),
            )
            for key in page_keys
        ]
        return ScanPage(
            items=items,
            next_after=page_keys[-1] if len(keys) > limit and page_keys else None,
            has_more=len(keys) > limit,
        )

    def _exact_store(self):
        """Return the base store when its exact vector arrays are available."""
        store = getattr(self.db, "store", None)
        matrix = getattr(store, "_vector_matrix", None)
        keys = getattr(store, "_keys", None)
        payloads = getattr(store, "_payloads", None)
        key_to_id = getattr(store, "_key_to_id", None)
        if (
            callable(matrix)
            and isinstance(keys, list)
            and isinstance(payloads, (list, tuple))
            and isinstance(key_to_id, dict)
            and len(keys) == len(payloads)
        ):
            return store
        return None

    def _indexed_candidate_indices(self, store, where):
        """Return exact base row ids from a loaded payload index, or ``None``.

        Only an already-loaded index that can answer ``where`` exactly is used.
        The base rows staged in the overlay are removed here; their staged puts
        are added separately after the compiled predicate judges them.  Any
        missing API, unloaded index, conservative plan, or uncertain shape
        returns ``None`` so the caller keeps the exact payload scan.
        """
        if where is None:
            return None
        exact = getattr(store, "exact_payload_candidates", None)
        if not callable(exact):
            return None
        try:
            keys = exact(where)
        except Exception:
            # The index is an optional shortcut; an uncertain index answer
            # must never weaken the exact transaction scan.
            return None
        if keys is None:
            return None
        operations = self._operations
        key_to_id = store._key_to_id
        return [
            key_to_id[key]
            for key in keys
            if key in key_to_id and key not in operations
        ]

    def _base_candidate_indices(self, store, predicate, where=None):
        """Return matching base row ids, or ``None`` when all base rows match."""
        keys = store._keys
        if predicate is None:
            if not self._operations:
                return None
            excluded = set()
            for key in self._operations:
                row_id = store._key_to_id.get(key)
                if row_id is not None:
                    excluded.add(row_id)
            if not excluded:
                return None
            return [index for index in range(len(keys)) if index not in excluded]
        indexed = self._indexed_candidate_indices(store, where)
        if indexed is not None:
            return indexed
        payloads = store._payloads
        operations = self._operations
        matching = []
        if operations:
            for index, (key, payload) in enumerate(zip(keys, payloads)):
                if key in operations:
                    continue
                if predicate(payload):
                    matching.append(index)
        else:
            for index, payload in enumerate(payloads):
                if predicate(payload):
                    matching.append(index)
        return matching

    def _staged_candidates(self, predicate):
        """Return ``(key, vector, payload)`` for staged puts visible to where."""
        staged = []
        for key, operation in self._operations.items():
            if operation[0] != "put":
                continue
            if predicate is None or predicate(operation[2]):
                staged.append((key, operation[1], operation[2]))
        return staged

    def _candidate_count(self, where) -> int:
        if where is None:
            return len(self)
        predicate = compile_where(where)
        store = self._exact_store()
        if store is None:
            return sum(
                1 for _, _, payload in self._records_refs() if predicate(payload)
            )
        base_ids = self._base_candidate_indices(store, predicate, where)
        base_count = len(store._keys) if base_ids is None else len(base_ids)
        return base_count + len(self._staged_candidates(predicate))

    def _search_candidate_count(self, where) -> int:
        return self._candidate_count(where)

    def _fast_search_rows(
        self, query, predicate, *, squared: bool, k: int, where=None
    ):
        """Rank exact base arrays plus the staged overlay without row copies.

        Returns ``(ordered rows, candidate_count)`` where each row is
        ``(distance, key, payload reference)``. ``None`` means the caller must
        use the row-scan fallback.
        """
        store = self._exact_store()
        if store is None:
            return None
        if not np.all(np.isfinite(query)):
            return None
        base_ids = self._base_candidate_indices(store, predicate, where)
        staged = self._staged_candidates(predicate)
        base_count = len(store._keys) if base_ids is None else len(base_ids)
        candidate_count = base_count + len(staged)
        rows: list[tuple[float, str, object]] = []
        if base_count:
            matrix, _norms = store._vector_matrix()
            matrix = np.asarray(matrix, dtype=float)
            if base_ids is None:
                base_matrix = matrix
                base_keys = store._keys
                base_payloads = store._payloads
            else:
                ids = np.asarray(base_ids, dtype=np.int64)
                base_matrix = matrix[ids]
                base_keys = [store._keys[int(index)] for index in ids]
                base_payloads = [store._payloads[int(index)] for index in ids]
            distances = _exact_distances(base_matrix, query, squared)
            for index in _top_indices(base_keys, distances, k):
                rows.append(
                    (
                        float(distances[index]),
                        base_keys[index],
                        base_payloads[index],
                    )
                )
        if staged:
            vectors = np.asarray([item[1] for item in staged], dtype=float)
            distances = _exact_distances(vectors, query, squared)
            staged_keys = [item[0] for item in staged]
            for index in _top_indices(staged_keys, distances, k):
                rows.append(
                    (
                        float(distances[index]),
                        staged_keys[index],
                        staged[index][2],
                    )
                )
        rows.sort(key=lambda item: (item[0], item[1]))
        return rows[:k], candidate_count

    def search(
        self,
        vector,
        k: int = 10,
        where=None,
        source: str | None = None,
        **kwargs,
    ) -> list[Match]:
        """Exact squared-L2 search over the transaction overlay."""
        return self._search(
            vector, k=k, where=where, source=source, owned=True, **kwargs
        )

    def _search_refs(
        self,
        vector,
        k: int = 10,
        where=None,
        source: str | None = None,
        **kwargs,
    ) -> list[Match]:
        """Internal read-only search; staged and stored payloads are refs."""
        return self._search(
            vector, k=k, where=where, source=source, owned=False, **kwargs
        )

    def _search(
        self,
        vector,
        k: int,
        where,
        source,
        *,
        owned: bool,
        **kwargs,
    ) -> list[Match]:
        self._check_open()
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if source not in (None, "vectors"):
            raise ValueError("transactions only search staged vectors")
        if kwargs:
            raise TypeError(
                "transaction search does not accept index options: "
                + ", ".join(sorted(kwargs))
            )
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"query must have {self.dim} dimensions")
        if not np.all(np.isfinite(query)):
            raise ValueError("query vector must contain finite values")
        predicate = compile_where(where)
        fast = self._fast_search_rows(
            query, predicate, squared=True, k=k, where=where
        )
        if fast is not None:
            rows, _candidates = fast
            return [
                Match(
                    key,
                    distance,
                    (
                        clone_payload(payload, f"payload for {key!r}")
                        if owned
                        else payload
                    ),
                )
                for distance, key, payload in rows
            ]
        keys = []
        payloads = []
        vectors = []
        for key, value, payload in self._records_refs():
            if predicate is not None and not predicate(payload):
                continue
            keys.append(key)
            payloads.append(payload)
            vectors.append(value)
        if not keys:
            return []
        matrix = np.asarray(vectors, dtype=float)
        distances = np.sum((matrix - query[None, :]) ** 2, axis=1)
        order = sorted(
            range(len(keys)),
            key=lambda index: (float(distances[index]), keys[index]),
        )[:k]
        return [
            Match(
                keys[index],
                float(distances[index]),
                (
                    clone_payload(
                        payloads[index], f"payload for {keys[index]!r}"
                    )
                    if owned
                    else payloads[index]
                ),
            )
            for index in order
        ]

    def search_with_budget(
        self,
        vector,
        k: int = 10,
        where=None,
        budget=None,
        source: str | None = None,
        calibration=None,
        **kwargs,
    ) -> BudgetedSearch:
        return self._search_with_budget(
            vector,
            k=k,
            where=where,
            budget=budget,
            source=source,
            calibration=calibration,
            owned=True,
            **kwargs,
        )

    def _search_with_budget_refs(
        self,
        vector,
        k: int = 10,
        where=None,
        budget=None,
        source: str | None = None,
        calibration=None,
        **kwargs,
    ) -> BudgetedSearch:
        """Internal budgeted search; staged and stored payloads are refs."""
        return self._search_with_budget(
            vector,
            k=k,
            where=where,
            budget=budget,
            source=source,
            calibration=calibration,
            owned=False,
            **kwargs,
        )

    def _search_with_budget(
        self,
        vector,
        k: int,
        where,
        budget,
        source,
        calibration,
        *,
        owned: bool,
        **kwargs,
    ) -> BudgetedSearch:
        self._check_open()
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if source not in (None, "vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")
        if calibration is not None:
            raise ValueError("calibration is not supported inside a transaction")
        budget = SearchBudget.from_dict(budget) if budget is not None else SearchBudget()
        query = np.asarray(vector, dtype=float)
        if query.shape != (self.dim,):
            raise ValueError(f"query must have {self.dim} dimensions")
        predicate = compile_where(where)
        started = time.perf_counter()
        fast = self._fast_search_rows(
            query, predicate, squared=False, k=k, where=where
        )
        if fast is not None:
            rows, candidate_count = fast
            matches = tuple(
                Match(
                    key,
                    distance,
                    (
                        clone_payload(payload, f"payload for {key!r}")
                        if owned
                        else payload
                    ),
                )
                for distance, key, payload in rows
            )
        else:
            keys = []
            payloads = []
            vectors = []
            for key, value, payload in self._records_refs():
                if predicate is not None and not predicate(payload):
                    continue
                keys.append(key)
                payloads.append(payload)
                vectors.append(value)
            candidate_count = len(keys)
            matches = ()
            if candidate_count:
                matrix = np.asarray(vectors, dtype=float)
                distances = np.linalg.norm(matrix - query, axis=1)
                order = sorted(
                    range(candidate_count),
                    key=lambda index: (float(distances[index]), keys[index]),
                )[:k]
                matches = tuple(
                    Match(
                        keys[index],
                        float(distances[index]),
                        (
                            clone_payload(
                                payloads[index],
                                f"payload for {keys[index]!r}",
                            )
                            if owned
                            else payloads[index]
                        ),
                    )
                    for index in order
                )
        latency_ms = (time.perf_counter() - started) * 1000.0
        budget_met = (
            (budget.latency_budget_ms is None or latency_ms <= budget.latency_budget_ms)
            and (budget.bytes_budget is None or budget.bytes_budget >= 0)
            and (
                budget.max_candidates is None
                or candidate_count <= budget.max_candidates
            )
        )
        explain = SearchExplain(
            lane=None,
            index="flat",
            source="vectors",
            candidates=candidate_count,
            nprobe=None,
            shards=1,
            bytes_read=0,
            bytes_estimated=False,
            latency_ms=latency_ms,
            recall_target=budget.recall_target,
            estimated_recall=1.0,
            recall_target_met=(
                True if budget.recall_target is not None else None
            ),
            budget_met=budget_met,
            fallback="transaction_scan",
        )
        return BudgetedSearch(matches, explain)

    def savepoint(self, name: str) -> None:
        self._check_open()
        if not isinstance(name, str) or not name:
            raise ValueError("savepoint name must be a non-empty string")
        self._savepoints.append((name, self._clone_operations(self._operations)))

    def release_savepoint(self, name: str) -> None:
        self._check_open()
        for index in range(len(self._savepoints) - 1, -1, -1):
            if self._savepoints[index][0] == name:
                del self._savepoints[index:]
                return
        raise KeyError(name)

    def rollback_to_savepoint(self, name: str) -> None:
        self._check_open()
        for index in range(len(self._savepoints) - 1, -1, -1):
            if self._savepoints[index][0] == name:
                self._operations = self._clone_operations(
                    self._savepoints[index][1]
                )
                # The restored map may contain deletes; keep the general
                # commit path unless the transaction is known all-put.
                self._all_puts = False
                self._key_checker_cache = None
                self._revision += 1
                del self._savepoints[index + 1 :]
                return
        raise KeyError(name)

    def commit(self):
        self._check_open()
        staged = self._operations
        if self._all_puts:
            writer = getattr(self.db, "_commit_staged_puts", None)
            if writer is not None:
                result = writer(staged)
            else:
                writer = getattr(self.db, "_commit_puts_owned", None)
                if writer is not None:
                    operations = [
                        (
                            (key, operation[1], operation[2])
                            if len(operation) == 3
                            else (key, operation[1], operation[2], operation[3])
                        )
                        for key, operation in staged.items()
                    ]
                    result = writer(operations)
                else:
                    operations = [
                        {
                            "op": "put",
                            "key": key,
                            "vector": operation[1],
                            "payload": operation[2],
                        }
                        for key, operation in staged.items()
                    ]
                    result = self.db._write_batch_owned(operations)
        else:
            operations = []
            for key, operation in staged.items():
                if operation[0] == "put":
                    operations.append(
                        {
                            "op": "put",
                            "key": key,
                            "vector": operation[1],
                            "payload": operation[2],
                        }
                    )
                else:
                    operations.append({"op": "delete", "key": key})
            result = self.db._write_batch_owned(operations)
        self._closed = True
        self._operations.clear()
        self._savepoints.clear()
        self._key_checker_cache = None
        self._revision += 1
        return result

    def rollback(self):
        self._closed = True
        self._operations.clear()
        self._savepoints.clear()
        self._key_checker_cache = None
        self._revision += 1

    def close(self):
        if not self._closed:
            self.rollback()

    def __enter__(self) -> "Transaction":
        self._check_open()
        return self

    def __exit__(self, exc_type, exc, traceback):
        if self._closed:
            return False
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        return False
