"""Backend for the Mycelium sidecar.

One ``MyceliumKV`` per sidecar. The backend owns the same exclusive
``<path>.lock`` as ``MyceliumDB``, so a second sidecar or database writer on the
same path is refused with ``DatabaseLockedError``. Vectors arrive as JSON float
arrays; payloads carry the document text and metadata so search results are
self-contained. The store uses compact snapshots when the dimension is a
multiple of 8.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import sys
import zipfile
import threading
from bisect import bisect_left
from pathlib import Path

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from mycelium.filters import compile_where
from mycelium.fsutil import fsync_directory as _fsync_directory, sha256_file as _sha256_file
from mycelium.payload_index import canonical
from mycelium.store import MyceliumKV
from mycelium.store.locking import DatabaseLockedError, FileLock

MAX_TOP_K = 1000
MAX_SCAN_LIMIT = 1000
MAX_SEARCH_BATCH = 64


class SidecarRequestError(ValueError):
    """A malformed client request; the server maps it to ``status``."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


class SidecarStoreError(SidecarRequestError):
    """The store cannot serve the request; the server answers 503."""

    def __init__(self, code: str, message: str):
        super().__init__(code, message, status=503)


def _atomic_copy_file(source: Path, target: Path) -> str:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp-{os.getpid()}")
    digest = hashlib.sha256()
    try:
        with source.open("rb") as reader, temporary.open("wb") as writer:
            while True:
                block = reader.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
                writer.write(block)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temporary, target)
        _fsync_directory(target.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return digest.hexdigest()


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def normalize_top_k(top_k) -> int:
    """Return the effective ``top_k`` or raise ``SidecarRequestError``.

    ``top_k`` must be an integer >= 1. Values above ``MAX_TOP_K`` are clamped
    and the caller echoes the effective value back to the client.
    """
    if isinstance(top_k, bool):
        raise SidecarRequestError("top_k_invalid", "top_k must be an integer >= 1")
    if isinstance(top_k, float) and not top_k.is_integer():
        raise SidecarRequestError("top_k_invalid", "top_k must be an integer >= 1")
    try:
        value = int(top_k)
    except (TypeError, ValueError):
        raise SidecarRequestError(
            "top_k_invalid", "top_k must be an integer >= 1"
        ) from None
    if value < 1:
        raise SidecarRequestError("top_k_invalid", "top_k must be >= 1")
    return min(value, MAX_TOP_K)


class _SingleStoreBackend:
    def __init__(
        self,
        path,
        dim: int | None = None,
        compact: bool = True,
        index: str = "flat",
        nprobe: int | None = None,
    ):
        self.path = Path(path)
        self.dim = dim
        self.compact = compact
        self.index_name = index
        self.nprobe = nprobe
        self.store: MyceliumKV | None = None
        self._lock = threading.RLock()
        self._file_lock: FileLock | None = None
        self._closed = False
        self._had_snapshot = False
        self._snapshot_sha256: str | None = None
        self._snapshot_sha_cache: tuple[tuple[int, int, int], str] | None = None
        self.last_search = {}
        self.open()

    @property
    def lock_path(self) -> Path:
        return Path(f"{self.path}.lock")

    def open(self) -> None:
        if self._closed:
            raise RuntimeError("backend is closed")
        with self._lock:
            if self._file_lock is None or not self._file_lock.held:
                self._file_lock = FileLock(self.lock_path).acquire()
            try:
                self._open_store()
            except Exception:
                self._file_lock.release()
                self._file_lock = None
                raise

    def _open_store(self) -> None:
        if self.path.exists():
            self._had_snapshot = True
            self.store = MyceliumKV.load(
                self.path, fsync=False, auto_flush=False
            )
            self.dim = self.store.dim
            self.compact = self.store.compact
            self.index_name = self.store.index_name
            self.nprobe = getattr(self.store._index, "nprobe", None)
            self._snapshot_sha_cache = None
            self._snapshot_sha256 = self._snapshot_sha()
        elif self.dim:
            self._create(self.dim)
            wal = Path(str(self.path) + ".wal")
            if wal.exists() and wal.stat().st_size:
                self.store._replay_log()

    def _create(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        compact = bool(self.compact and dim % 8 == 0)
        index_kwargs = {}
        if self.nprobe is not None and self.index_name in {"ivf", "e8ivf"}:
            index_kwargs["nprobe"] = self.nprobe
        self.store = MyceliumKV(
            dim,
            index=self.index_name,
            compact=compact,
            path=self.path,
            auto_flush=False,
            fsync=False,
            **index_kwargs,
        )
        self.dim = dim
        self.compact = compact
        self.index_name = self.store.index_name
        self.nprobe = getattr(self.store._index, "nprobe", None)
        self._had_snapshot = False
        self._snapshot_sha256 = None
        self._snapshot_sha_cache = None

    def _snapshot_sha(self, info: os.stat_result | None = None) -> str | None:
        if info is None:
            try:
                info = self.path.stat()
            except FileNotFoundError:
                self._snapshot_sha_cache = None
                return None
        size = info.st_size
        if size == 0:
            self._snapshot_sha_cache = None
            return None
        key = (info.st_mtime_ns, size, info.st_ino)
        cache = self._snapshot_sha_cache
        if cache is not None and cache[0] == key:
            return cache[1]
        digest = _sha256_file(self.path)
        self._snapshot_sha_cache = (key, digest)
        return digest

    def _ensure(self, dim: int) -> None:
        if self.store is None:
            self._create(dim)
        if self.store.dim != dim:
            raise ValueError(
                f"index holds {self.store.dim}D vectors, got {dim}D"
            )

    def _require_lock(self) -> None:
        if self._closed:
            raise RuntimeError("backend is closed")
        if self._file_lock is None or not self._file_lock.held:
            raise DatabaseLockedError(
                f"database is locked by another process: {self.lock_path}"
            )

    def store_state(self) -> str:
        """Return ``open``, ``empty``, ``closed``, or ``damaged``."""
        if self._closed:
            return "closed"
        if self.store is None:
            return "empty" if self.dim is None else "closed"
        if self._had_snapshot:
            if not self.path.exists() or self.path.stat().st_size == 0:
                return "damaged"
        return "open"

    def _require_store(self) -> None:
        state = self.store_state()
        if state == "open":
            return
        if state in {"closed", "empty"}:
            raise SidecarStoreError(
                "MYCELIUM_STORE_NOT_OPEN", "the store is not open"
            )
        raise SidecarStoreError(
            "MYCELIUM_STORE_DAMAGED",
            f"snapshot is missing or empty: {self.path}",
        )

    def _search_vector(self, vector) -> np.ndarray:
        if vector is None:
            raise SidecarRequestError(
                "vector_required", "search requires a vector array"
            )
        if not isinstance(vector, list):
            raise SidecarRequestError(
                "vector_required", "search vector must be a JSON array"
            )
        if not vector:
            raise SidecarRequestError(
                "vector_invalid", "search vector must not be empty"
            )
        try:
            query = np.asarray(vector, dtype=float)
        except (TypeError, ValueError):
            raise SidecarRequestError(
                "vector_invalid", "search vector must contain only numbers"
            ) from None
        if query.ndim != 1:
            raise SidecarRequestError(
                "vector_invalid", "search vector must be one-dimensional"
            )
        dim = self.store.dim if self.store is not None else self.dim
        if dim is not None and query.shape[0] != dim:
            raise SidecarRequestError(
                "vector_dim_mismatch",
                f"query must be {dim}D, got {query.shape[0]}D",
            )
        return query

    def index(self, items) -> dict:
        if not isinstance(items, list) or not items:
            raise ValueError("items must be a non-empty list")
        with self._lock:
            self._require_lock()
            first = items[0]
            if not isinstance(first, dict):
                raise ValueError("each item must be an object")
            first_vector = first.get("vector")
            if not isinstance(first_vector, list) or not first_vector:
                raise ValueError("each item needs a vector of the same width")
            dim = len(first_vector)
            self._ensure(dim)
            self._require_store()
            keys = []
            vectors = []
            payloads = []
            for item in items:
                if not isinstance(item, dict):
                    raise ValueError("each item must be an object")
                key = item.get("id")
                vector = item.get("vector")
                if not isinstance(key, str) or not key:
                    raise ValueError("each item needs a string id")
                if not isinstance(vector, list) or len(vector) != dim:
                    raise ValueError("each item needs a vector of the same width")
                keys.append(key)
                vectors.append(vector)
                payloads.append(
                    {
                        "text": item.get("text", ""),
                        "metadata": item.get("metadata") or {},
                    }
                )
            self.store.put_many(keys, vectors, payloads)
            return {
                "indexed": len(keys),
                "count": len(self.store),
                "dim": self.store.dim,
                "compact": self.store.compact,
            }

    def _validate_search_filters(self, where, prefix, after, before):
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
        ):
            if value is not None and not isinstance(value, str):
                raise SidecarRequestError(
                    "search_invalid", f"{name} must be a string or null"
                )
        try:
            return compile_where(where)
        except (TypeError, ValueError) as error:
            raise SidecarRequestError("where_invalid", str(error)) from None

    def _filtered_search_keys(
        self, where, predicate, prefix, after, before
    ) -> tuple[list[str], set[str] | None]:
        keys = [
            key
            for key in self.store._keys
            if (prefix is None or key.startswith(prefix))
            and (after is None or key > after)
            and (before is None or key < before)
        ]
        candidate_keys = None
        if predicate is not None:
            candidate_keys = self.store.payload_candidates(where)
            if candidate_keys is not None:
                keys = [key for key in keys if key in candidate_keys]
            payload_reader = getattr(
                self.store, "_payload_ref", self.store.payload_for_key
            )
            if keys:
                keys = [
                    key
                    for key in keys
                    if predicate(payload_reader(key))
                ]
        return keys, candidate_keys

    def _format_results(self, query, matches) -> list[dict]:
        query_norm = float(np.linalg.norm(query))
        results = []
        for match in matches:
            payload = match.payload or {}
            stored = self.store._vectors[self.store._key_to_id[match.key]]
            denominator = query_norm * float(np.linalg.norm(stored))
            score = (
                float(np.dot(query, stored) / denominator)
                if denominator
                else 0.0
            )
            results.append(
                {
                    "id": match.key,
                    "text": payload.get("text", ""),
                    "metadata": payload.get("metadata") or {},
                    "score": round(score, 6),
                    "distance": round(1.0 - score, 6),
                }
            )
        return results

    def _search_kwargs(self) -> dict:
        search_kwargs = {}
        if self.nprobe is not None and self.index_name in {"ivf", "e8ivf"}:
            search_kwargs["nprobe"] = self.nprobe
        return search_kwargs

    def search(
        self,
        vector,
        top_k: int = 5,
        where=None,
        prefix=None,
        after=None,
        before=None,
        explain: bool = False,
        include_metadata: bool = False,
    ):
        top_k = normalize_top_k(top_k)
        if not isinstance(explain, bool):
            raise SidecarRequestError(
                "search_invalid", "explain must be a boolean"
            )
        predicate = self._validate_search_filters(where, prefix, after, before)
        with self._lock:
            self._require_lock()
            self._require_store()
            query = self._search_vector(vector)
            candidate_keys = None
            keys = None
            used_index = False
            filtered = (
                predicate is not None
                or prefix is not None
                or after is not None
                or before is not None
            )
            nearest = getattr(
                self.store, "_nearest_refs", self.store.nearest
            )
            if filtered:
                keys, candidate_keys = self._filtered_search_keys(
                    where, predicate, prefix, after, before
                )
                matches = (
                    nearest(query, k=min(top_k, len(keys)), keys=keys)
                    if keys
                    else []
                )
            else:
                used_index = True
                matches = nearest(
                    query, k=top_k, **self._search_kwargs()
                )
            if used_index:
                candidates = getattr(
                    self.store._index, "last_candidate_count", len(matches)
                )
                searched = getattr(
                    self.store._index, "last_scanned", len(self.store)
                )
            else:
                candidates = len(keys) if keys is not None else 0
                searched = len(keys) if keys is not None else 0
            self.last_search = {
                "candidates": candidates,
                "searched": searched,
            }
            results = self._format_results(query, matches)
            if explain or include_metadata:
                payload = {
                    "results": results,
                    "candidates": candidates,
                    "searched": searched,
                }
                if explain:
                    indexed = predicate is not None and candidate_keys is not None
                    payload["plan"] = {
                        "mode": "index" if indexed else "scan",
                        "indexed": indexed,
                        "candidate_count": (
                            len(keys) if keys is not None else candidates
                        ),
                    }
                return payload
            return results

    def search_batch(
        self,
        vectors,
        top_k: int = 5,
        where=None,
        prefix=None,
        after=None,
        before=None,
        explain: bool = False,
    ) -> dict:
        top_k = normalize_top_k(top_k)
        if not isinstance(vectors, list) or not vectors:
            raise SidecarRequestError(
                "vectors_required",
                "search-batch requires a non-empty array of vectors",
            )
        if len(vectors) > MAX_SEARCH_BATCH:
            raise SidecarRequestError(
                "vectors_invalid",
                f"search-batch accepts at most {MAX_SEARCH_BATCH} vectors",
            )
        if any(not isinstance(vector, list) for vector in vectors):
            raise SidecarRequestError(
                "vector_required",
                "each search-batch entry must be a JSON array",
            )
        if not isinstance(explain, bool):
            raise SidecarRequestError(
                "search_invalid", "explain must be a boolean"
            )
        predicate = self._validate_search_filters(where, prefix, after, before)
        with self._lock:
            self._require_lock()
            self._require_store()
            queries = [self._search_vector(vector) for vector in vectors]
            candidate_keys = None
            keys = None
            filtered = (
                predicate is not None
                or prefix is not None
                or after is not None
                or before is not None
            )
            if filtered:
                keys, candidate_keys = self._filtered_search_keys(
                    where, predicate, prefix, after, before
                )
                batch_keys = getattr(
                    self.store,
                    "_nearest_batch_keys_refs",
                    self.store.nearest_batch_keys,
                )
                raw_matches = (
                    batch_keys(
                        queries, k=min(top_k, len(keys)), keys=keys
                    )
                    if keys
                    else [[] for _ in queries]
                )
                candidates_list = [len(keys)] * len(queries)
                searched_list = [len(keys)] * len(queries)
            else:
                nearest_batch = getattr(
                    self.store,
                    "_nearest_batch_refs",
                    self.store.nearest_batch,
                )
                raw_matches = nearest_batch(
                    queries, k=top_k, **self._search_kwargs()
                )
                if len(raw_matches) != len(queries):
                    raw_matches = [
                        raw_matches[index] if index < len(raw_matches) else []
                        for index in range(len(queries))
                    ]
                if self.index_name == "flat":
                    candidates_list = [len(matches) for matches in raw_matches]
                    searched_list = [len(matches) for matches in raw_matches]
                else:
                    last_candidates = getattr(
                        self.store._index, "last_candidate_count", None
                    )
                    last_scanned = getattr(
                        self.store._index, "last_scanned", None
                    )
                    candidates_list = [
                        last_candidates
                        if last_candidates is not None
                        else len(matches)
                        for matches in raw_matches
                    ]
                    searched_list = [
                        last_scanned
                        if last_scanned is not None
                        else len(matches)
                        for matches in raw_matches
                    ]
            results = [
                self._format_results(query, matches)
                for query, matches in zip(queries, raw_matches)
            ]
            self.last_search = {
                "candidates": candidates_list[-1] if candidates_list else 0,
                "searched": searched_list[-1] if searched_list else 0,
            }
            payload = {
                "results": results,
                "candidates": candidates_list,
                "searched": searched_list,
            }
            if explain:
                indexed = predicate is not None and candidate_keys is not None
                payload["plans"] = [
                    {
                        "mode": "index" if indexed else "scan",
                        "indexed": indexed,
                        "candidate_count": (
                            len(keys)
                            if keys is not None
                            else candidates_list[index]
                        ),
                    }
                    for index in range(len(queries))
                ]
            return payload

    def get(self, key) -> dict:
        if not isinstance(key, str) or not key:
            raise SidecarRequestError("id_required", "get requires a string id")
        with self._lock:
            self._require_lock()
            self._require_store()
            try:
                vector, payload = self.store.get(key)
            except KeyError:
                return {"key": key, "vector": None, "payload": None, "found": False}
            return {
                "key": key,
                "vector": np.asarray(vector).tolist(),
                "payload": payload,
                "found": True,
            }

    def get_many(self, ids) -> list[dict]:
        if not isinstance(ids, list) or any(not isinstance(key, str) for key in ids):
            raise SidecarRequestError(
                "ids_required", "get-many requires an array of string ids"
            )
        with self._lock:
            self._require_lock()
            self._require_store()
            items = []
            for key in ids:
                try:
                    vector, payload = self.store.get(key)
                except KeyError:
                    items.append(
                        {"key": key, "vector": None, "payload": None, "found": False}
                    )
                else:
                    items.append(
                        {
                            "key": key,
                            "vector": np.asarray(vector).tolist(),
                            "payload": payload,
                            "found": True,
                        }
                    )
            return items

    def scan(
        self,
        prefix=None,
        after=None,
        before=None,
        limit=100,
        reverse=False,
        where=None,
        include_vectors=False,
    ) -> dict:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise SidecarRequestError("limit_invalid", "limit must be an integer >= 1")
        limit = min(limit, MAX_SCAN_LIMIT)
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
        ):
            if value is not None and not isinstance(value, str):
                raise SidecarRequestError(
                    "scan_invalid", f"{name} must be a string or null"
                )
        if not isinstance(reverse, bool):
            raise SidecarRequestError("scan_invalid", "reverse must be a boolean")
        if not isinstance(include_vectors, bool):
            raise SidecarRequestError(
                "scan_invalid", "include_vectors must be a boolean"
            )
        try:
            predicate = compile_where(where)
        except (TypeError, ValueError) as error:
            raise SidecarRequestError("where_invalid", str(error)) from None
        with self._lock:
            self._require_lock()
            self._require_store()
            keys = [
                key
                for key in self.store.ordered_keys(reverse=reverse)
                if (prefix is None or key.startswith(prefix))
                and (
                    after is None
                    or (key < after if reverse else key > after)
                )
                and (before is None or key < before)
            ]
            if predicate is not None:
                candidate_keys = self.store.payload_candidates(where)
                if candidate_keys is not None:
                    keys = [key for key in keys if key in candidate_keys]
                if keys:
                    keys = [
                        key
                        for key in keys
                        if predicate(self.store.payload_for_key(key))
                    ]
            page_keys = keys[:limit]
            items = []
            for key in page_keys:
                payload = self.store.payload_for_key(key)
                items.append(
                    {
                        "key": key,
                        "payload": payload,
                        "vector": (
                            np.asarray(
                                self.store.vector_for_key(key, copy=False)
                            ).tolist()
                            if include_vectors
                            else None
                        ),
                    }
                )
            return {
                "items": items,
                "next_after": (
                    page_keys[-1] if len(keys) > limit and page_keys else None
                ),
                "has_more": len(keys) > limit,
            }

    def count(self, where=None, prefix=None, after=None, before=None) -> int:
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
        ):
            if value is not None and not isinstance(value, str):
                raise SidecarRequestError(
                    "scan_invalid", f"{name} must be a string or null"
                )
        try:
            predicate = compile_where(where)
        except (TypeError, ValueError) as error:
            raise SidecarRequestError("where_invalid", str(error)) from None
        with self._lock:
            self._require_lock()
            self._require_store()
            if (
                predicate is None
                and prefix is None
                and after is None
                and before is None
            ):
                return len(self.store)
            keys = [
                key
                for key in self.store._keys
                if (prefix is None or key.startswith(prefix))
                and (after is None or key > after)
                and (before is None or key < before)
            ]
            if predicate is None:
                return len(keys)
            candidate_keys = self.store.payload_candidates(where)
            if candidate_keys is not None:
                keys = [key for key in keys if key in candidate_keys]
            if not keys:
                return 0
            return sum(
                1 for key in keys if predicate(self.store.payload_for_key(key))
            )

    def _item_payload(self, item, *, position=None) -> dict:
        label = "item" if position is None else f"operation {position}"
        metadata = item.get("metadata")
        if metadata is None:
            metadata = {}
        if not isinstance(metadata, dict):
            raise SidecarRequestError(
                "metadata_invalid", f"{label} metadata must be an object"
            )
        text = item.get("text", "")
        if not isinstance(text, str):
            raise SidecarRequestError(
                "text_invalid", f"{label} text must be a string"
            )
        return {"text": text, "metadata": metadata}

    def _item_vector(self, item, *, position=None) -> list:
        label = "item" if position is None else f"operation {position}"
        vector = item.get("vector")
        width = self.store.dim if self.store is not None else self.dim
        if not isinstance(vector, list) or not vector:
            raise SidecarRequestError(
                "vector_invalid",
                f"{label} needs a non-empty vector"
                + (f" of width {width}" if width is not None else ""),
            )
        if width is not None and len(vector) != width:
            raise SidecarRequestError(
                "vector_invalid", f"{label} needs a vector of width {width}"
            )
        return vector

    def _item_key(self, item, *, position=None) -> str:
        label = "item" if position is None else f"operation {position}"
        key = item.get("id", item.get("key"))
        if not isinstance(key, str) or not key:
            raise SidecarRequestError(
                "id_required", f"{label} needs a string id"
            )
        return key

    def _current(self, key) -> dict | None:
        try:
            payload = self.store.payload_for_key(key)
        except KeyError:
            return None
        return {
            "id": key,
            "text": payload.get("text", ""),
            "metadata": payload.get("metadata") or {},
        }

    def put(self, item) -> dict:
        if not isinstance(item, dict):
            raise SidecarRequestError("item_required", "put needs an object")
        with self._lock:
            self._require_lock()
            key = self._item_key(item)
            vector = self._item_vector(item)
            payload = self._item_payload(item)
            self._ensure(len(vector))
            self._require_store()
            self.store.put_many([key], [vector], [payload])
            return {"count": len(self.store)}

    def write_batch(self, ops) -> dict:
        if not isinstance(ops, list):
            raise SidecarRequestError(
                "ops_required", "write-batch needs an ops array"
            )
        operations = []
        for position, operation in enumerate(ops):
            if not isinstance(operation, dict):
                raise SidecarRequestError(
                    "batch_invalid", f"operation {position} must be an object"
                )
            name = operation.get("op")
            key = self._item_key(operation, position=position)
            if name == "put":
                operations.append(
                    {
                        "op": "put",
                        "key": key,
                        "vector": self._item_vector(
                            operation, position=position
                        ),
                        "payload": self._item_payload(
                            operation, position=position
                        ),
                    }
                )
            elif name == "delete":
                operations.append({"op": "delete", "key": key})
            else:
                raise SidecarRequestError(
                    "batch_invalid",
                    f"operation {position} op must be put or delete",
                )
        with self._lock:
            self._require_lock()
            put_dims = [
                len(operation["vector"])
                for operation in operations
                if operation["op"] == "put"
            ]
            if put_dims:
                self._ensure(put_dims[0])
                if any(width != put_dims[0] for width in put_dims):
                    raise SidecarRequestError(
                        "batch_invalid",
                        "all put operations must use the same vector width",
                    )
            self._require_store()
            try:
                result = self.store.write_batch(operations)
            except (TypeError, ValueError) as error:
                raise SidecarRequestError("batch_invalid", str(error)) from None
            return result

    def compare_and_set(self, item) -> dict:
        if not isinstance(item, dict):
            raise SidecarRequestError(
                "item_required", "compare-and-set needs an object"
            )
        if "expected" not in item:
            raise SidecarRequestError(
                "expected_required", "compare-and-set needs expected"
            )
        expected = item["expected"]
        if expected != "<absent>" and not isinstance(expected, dict):
            raise SidecarRequestError(
                "expected_invalid",
                'expected must be "<absent>" or an object',
            )
        with self._lock:
            self._require_lock()
            key = self._item_key(item)
            vector = self._item_vector(item)
            payload = self._item_payload(item)
            self._ensure(len(vector))
            self._require_store()
            exists = key in self.store
            applied = False
            if expected == "<absent>":
                if not exists:
                    self.store.put_many([key], [vector], [payload])
                    applied = True
            elif exists:
                _, current_payload = self.store.get(key)
                expected_payload = {
                    "text": expected.get("text", ""),
                    "metadata": expected.get("metadata") or {},
                }
                if canonical(current_payload) == canonical(expected_payload):
                    self.store.put_many([key], [vector], [payload])
                    applied = True
            return {"applied": applied, "current": self._current(key)}

    def update(self, item) -> dict:
        if not isinstance(item, dict):
            raise SidecarRequestError("item_required", "update needs an object")
        if "payload" in item and "merge_payload" in item:
            raise SidecarRequestError(
                "update_invalid", "update accepts payload or merge_payload, not both"
            )
        if "vector" not in item and "payload" not in item and "merge_payload" not in item:
            raise SidecarRequestError(
                "update_invalid", "update needs a vector, payload, or merge_payload"
            )
        with self._lock:
            self._require_lock()
            self._require_store()
            key = self._item_key(item)
            if key not in self.store:
                return {"ok": False, "count": len(self.store)}
            current_vector, current_payload = self.store.get(key)
            if "vector" in item:
                vector = self._item_vector(item)
            else:
                vector = current_vector
            if "payload" in item:
                payload = item["payload"]
            elif "merge_payload" in item:
                merge = item["merge_payload"]
                if not isinstance(merge, dict):
                    raise SidecarRequestError(
                        "update_invalid", "merge_payload must be an object"
                    )
                if not isinstance(current_payload, dict):
                    raise SidecarRequestError(
                        "update_invalid",
                        "cannot merge into a non-object payload",
                    )
                payload = dict(current_payload)
                payload.update(merge)
            else:
                payload = current_payload
            try:
                self.store.put_many([key], [vector], [payload])
            except (TypeError, ValueError) as error:
                raise SidecarRequestError("update_invalid", str(error)) from None
            return {"ok": True, "count": len(self.store)}

    def delete_prefix(self, prefix) -> int:
        if not isinstance(prefix, str) or not prefix:
            raise SidecarRequestError(
                "prefix_required", "delete-prefix needs a non-empty prefix"
            )
        with self._lock:
            self._require_lock()
            self._require_store()
            keys = [
                key for key in self.store._keys if key.startswith(prefix)
            ]
            return self._delete_keys(keys)

    def delete_many(self, ids) -> dict:
        if not isinstance(ids, list) or any(not isinstance(key, str) for key in ids):
            raise SidecarRequestError(
                "ids_required", "delete-many requires an array of string ids"
            )
        with self._lock:
            self._require_lock()
            self._require_store()
            missing = [key for key in ids if key not in self.store]
            deleted = self.store.delete_many(ids)
            return {"deleted": deleted, "missing": missing}

    def _delete_keys(self, keys) -> int:
        if not keys:
            return 0
        return self.store.delete_many(sorted(set(keys)))

    def delete_where(
        self, where=None, prefix=None, after=None, before=None
    ) -> int:
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
        ):
            if value is not None and not isinstance(value, str):
                raise SidecarRequestError(
                    "scan_invalid", f"{name} must be a string or null"
                )
        if where is None and prefix is None and after is None and before is None:
            raise SidecarRequestError(
                "filter_required",
                "delete-where needs a filter; use /reset to delete everything",
            )
        try:
            predicate = compile_where(where)
        except (TypeError, ValueError) as error:
            raise SidecarRequestError("where_invalid", str(error)) from None
        with self._lock:
            self._require_lock()
            self._require_store()
            keys = [
                key
                for key in self.store._keys
                if (prefix is None or key.startswith(prefix))
                and (after is None or key > after)
                and (before is None or key < before)
            ]
            if predicate is not None:
                candidate_keys = self.store.payload_candidates(where)
                if candidate_keys is not None:
                    keys = [key for key in keys if key in candidate_keys]
                if keys:
                    keys = [
                        key
                        for key in keys
                        if predicate(self.store.payload_for_key(key))
                    ]
            return self._delete_keys(keys)

    def delete_range(self, start=None, end=None) -> int:
        if start is None and end is None:
            raise SidecarRequestError(
                "range_required",
                "delete-range needs start or end; use /reset to delete everything",
            )
        if start is not None and not isinstance(start, str):
            raise SidecarRequestError("scan_invalid", "start must be a string or null")
        if end is not None and not isinstance(end, str):
            raise SidecarRequestError("scan_invalid", "end must be a string or null")
        with self._lock:
            self._require_lock()
            self._require_store()
            ordered = self.store.ordered_keys()
            first = 0 if start is None else bisect_left(ordered, start)
            last = len(ordered) if end is None else bisect_left(ordered, end)
            return self._delete_keys(ordered[first:last])

    def delete(self, key: str) -> bool:
        with self._lock:
            self._require_lock()
            self._require_store()
            if self.store is None:
                return False
            try:
                self.store.delete(str(key))
            except KeyError:
                return False
            return True

    def flush(self) -> dict:
        with self._lock:
            self._require_lock()
            if self.store is not None:
                self.store.save(self.path)
                self._had_snapshot = True
                self._snapshot_sha_cache = None
                self._snapshot_sha256 = self._snapshot_sha()
            return self.stats()

    def reset(self) -> dict:
        with self._lock:
            self._require_lock()
            dim = self.store.dim if self.store is not None else self.dim
            self.store = None
            self.path.unlink(missing_ok=True)
            Path(str(self.path) + ".wal").unlink(missing_ok=True)
            self._snapshot_sha256 = None
            self._snapshot_sha_cache = None
            if dim:
                self._create(dim)
            return self.stats()

    def verify(self) -> dict:
        """Compare the live store with its snapshot and report a verdict."""
        with self._lock:
            self._require_lock()
            state = self.store_state()
            if state == "closed":
                raise SidecarStoreError(
                    "MYCELIUM_STORE_NOT_OPEN", "the store is not open"
                )
            report = {
                "path": str(self.path),
                "dim": self.dim,
                "count": len(self.store),
                "compact": bool(self.store.compact),
            }
            if state == "damaged":
                return {
                    "ok": False,
                    "code": "MYCELIUM_STORE_DAMAGED",
                    "error": f"snapshot is missing or empty: {self.path}",
                    **report,
                }
            if not self.path.exists():
                return {
                    "ok": False,
                    "code": "MYCELIUM_SNAPSHOT_MISSING",
                    "error": f"snapshot has not been flushed: {self.path}",
                    **report,
                }
            current_sha256 = _sha256_file(self.path)
            if (
                self._snapshot_sha256 is not None
                and current_sha256 != self._snapshot_sha256
            ):
                return {
                    "ok": False,
                    "code": "MYCELIUM_SNAPSHOT_CORRUPT",
                    "error": "snapshot bytes changed after the last flush",
                    **report,
                }
            try:
                loaded = MyceliumKV.load(
                    self.path,
                    repair_wal=False,
                    log=False,
                    auto_flush=False,
                )
            except Exception as error:  # noqa: BLE001 — report, do not raise
                return {
                    "ok": False,
                    "code": "MYCELIUM_SNAPSHOT_CORRUPT",
                    "error": str(error),
                    **report,
                }
            problems = []
            if loaded.dim != self.dim:
                problems.append(
                    f"snapshot dimension is {loaded.dim}, not {self.dim}"
                )
            elif loaded._keys != self.store._keys:
                problems.append("snapshot keys do not match the open store")
            else:
                for key, expected, actual in zip(
                    self.store._keys, self.store._vectors, loaded._vectors
                ):
                    if not np.allclose(actual, expected, atol=1e-5):
                        problems.append(f"snapshot vector for {key!r} differs")
                        break
                if loaded._payloads != self.store._payloads:
                    problems.append("snapshot payloads do not match the open store")
            if problems:
                return {
                    "ok": False,
                    "code": "MYCELIUM_SNAPSHOT_MISMATCH",
                    "error": "; ".join(problems),
                    **report,
                }
            second_sha256 = _sha256_file(self.path)
            if second_sha256 != current_sha256:
                return {
                    "ok": False,
                    "code": "MYCELIUM_SNAPSHOT_CORRUPT",
                    "error": "snapshot bytes changed while it was being verified",
                    **report,
                }
            self._snapshot_sha256 = current_sha256
            self._snapshot_sha_cache = None
            return {
                "ok": True,
                **report,
                "codes_ok": True if self.store.compact else None,
                "snapshot": {
                    "path": str(self.path),
                    "bytes": self.path.stat().st_size,
                    "sha256": current_sha256,
                },
            }

    def backup(self, destination) -> dict:
        if not isinstance(destination, str) or not destination:
            raise SidecarRequestError(
                "path_required", "backup requires a destination path"
            )
        target = Path(destination)
        with self._lock:
            self._require_lock()
            self._require_store()
            self.store.save(self.path)
            self._had_snapshot = True
            self._snapshot_sha_cache = None
            digest = _atomic_copy_file(self.path, target)
            info = self.path.stat()
            self._snapshot_sha_cache = (
                (info.st_mtime_ns, info.st_size, info.st_ino),
                digest,
            )
            self._snapshot_sha256 = digest
            return {
                "path": str(target),
                "bytes": info.st_size,
                "count": len(self.store),
                "dim": self.dim,
                "sha256": digest,
            }

    def stats(self) -> dict:
        with self._lock:
            try:
                info = self.path.stat()
                size = info.st_size
            except FileNotFoundError:
                info = None
                size = 0
            wal = Path(str(self.path) + ".wal")
            try:
                wal_size = wal.stat().st_size
            except FileNotFoundError:
                wal_size = 0
            return {
                "store": self.store_state(),
                "count": len(self.store) if self.store is not None else 0,
                "dim": self.store.dim if self.store is not None else self.dim,
                "compact": (
                    self.store.compact if self.store is not None else self.compact
                ),
                "index": (
                    self.store.index_name if self.store is not None else self.index_name
                ),
                "nprobe": (
                    getattr(self.store._index, "nprobe", None)
                    if self.store is not None
                    else self.nprobe
                ),
                "snapshot_mb": round(size / 1e6, 3),
                "snapshot_bytes": size,
                "snapshot_sha256": self._snapshot_sha(info) if size else None,
                "wal_mb": round(wal_size / 1e6, 3),
                "wal_bytes": wal_size,
                "path": str(self.path),
                "locked": self._file_lock is not None and self._file_lock.held,
                "readonly": False,
            }

    def healthy(self) -> bool:
        return (
            self.store_state() in {"open", "empty"}
            and self._file_lock is not None
            and self._file_lock.held
        )

    def health_code(self) -> str | None:
        if self._closed or (self.store is None and self.dim is not None):
            return "MYCELIUM_STORE_NOT_OPEN"
        if self._file_lock is None or not self._file_lock.held:
            return "database_locked"
        if self.store_state() == "damaged":
            return "MYCELIUM_STORE_DAMAGED"
        return None

    def health_error(self) -> str | None:
        if self._closed:
            return "backend is closed"
        if self.store is None and self.dim is not None:
            return "the store is not open"
        if self._file_lock is None or not self._file_lock.held:
            return f"database is locked by another process: {self.lock_path}"
        if self.store_state() == "damaged":
            return f"snapshot is missing or empty: {self.path}"
        return None

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.store = None
            if self._file_lock is not None:
                self._file_lock.release()
                self._file_lock = None

    def __enter__(self) -> "_SingleStoreBackend":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()


COLLECTION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")


class MyceliumBackend:
    """A sidecar over named collections, each with its own dimension."""

    DEFAULT_COLLECTION = "default"

    def __init__(
        self,
        path,
        dim: int | None = None,
        compact: bool = True,
        index: str = "flat",
        nprobe: int | None = None,
    ):
        self.path = Path(path)
        self.compact = compact
        self.index_name = index
        self.nprobe = nprobe
        self._lock = threading.RLock()
        self._closed = False
        self._stores: dict[str, _SingleStoreBackend] = {}
        self._stores[self.DEFAULT_COLLECTION] = _SingleStoreBackend(
            self.path,
            dim=dim,
            compact=compact,
            index=index,
            nprobe=nprobe,
        )
        self._discover()

    @property
    def lock_path(self) -> Path:
        return self._stores[self.DEFAULT_COLLECTION].lock_path

    @property
    def store(self) -> MyceliumKV | None:
        return self._stores[self.DEFAULT_COLLECTION].store

    @property
    def _file_lock(self):
        return self._stores[self.DEFAULT_COLLECTION]._file_lock

    @property
    def dim(self):
        return self._stores[self.DEFAULT_COLLECTION].dim

    @property
    def last_search(self) -> dict:
        return self._stores[self.DEFAULT_COLLECTION].last_search

    def last_search_for(self, collection="default") -> dict:
        return self._single(collection).last_search

    def _collection_name(self, name) -> str:
        if not isinstance(name, str) or not COLLECTION_NAME.fullmatch(name):
            raise SidecarRequestError(
                "collection_invalid",
                "collection must be 1-64 letters, digits, dot, dash, or underscore",
            )
        return name

    def _path_for(self, name: str) -> Path:
        if name == self.DEFAULT_COLLECTION:
            return self.path
        suffix = self.path.suffix or ".npz"
        return self.path.with_name(f"{self.path.stem}.{name}{suffix}")

    def _discover(self) -> None:
        suffix = self.path.suffix or ".npz"
        pattern = f"{self.path.stem}.*{suffix}"
        for candidate in self.path.parent.glob(pattern):
            name = candidate.name[len(self.path.stem) + 1 : -len(suffix)]
            if name == self.DEFAULT_COLLECTION or not COLLECTION_NAME.fullmatch(name):
                continue
            if name in self._stores:
                continue
            try:
                self._stores[name] = _SingleStoreBackend(
                    candidate,
                    dim=None,
                    compact=self.compact,
                    index=self.index_name,
                    nprobe=self.nprobe,
                )
            except DatabaseLockedError:
                raise

    def _single(self, collection="default", *, create: bool = False):
        name = self._collection_name(collection)
        with self._lock:
            if self._closed:
                raise RuntimeError("backend is closed")
            backend = self._stores.get(name)
            if backend is not None:
                return backend
            if not create:
                raise SidecarRequestError(
                    "collection_not_found",
                    f"collection {name!r} does not exist",
                    status=404,
                )
            backend = _SingleStoreBackend(
                self._path_for(name),
                dim=None,
                compact=self.compact,
                index=self.index_name,
                nprobe=self.nprobe,
            )
            self._stores[name] = backend
            return backend

    def index(self, items, collection="default") -> dict:
        return self._single(collection, create=True).index(items)

    def search(self, vector, top_k=5, where=None, prefix=None, after=None,
               before=None, explain=False, collection="default",
               include_metadata=False):
        return self._single(collection).search(
            vector,
            top_k,
            where,
            prefix,
            after,
            before,
            explain,
            include_metadata,
        )

    def search_batch(self, vectors, top_k=5, where=None, prefix=None,
                     after=None, before=None, explain=False,
                     collection="default") -> dict:
        return self._single(collection).search_batch(
            vectors,
            top_k,
            where,
            prefix,
            after,
            before,
            explain,
        )

    def get(self, key, collection="default") -> dict:
        return self._single(collection).get(key)

    def get_many(self, ids, collection="default") -> list[dict]:
        return self._single(collection).get_many(ids)

    def scan(self, prefix=None, after=None, before=None, limit=100,
             reverse=False, where=None, include_vectors=False,
             collection="default") -> dict:
        return self._single(collection).scan(
            prefix, after, before, limit, reverse, where, include_vectors
        )

    def count(self, where=None, prefix=None, after=None, before=None,
              collection="default") -> int:
        return self._single(collection).count(where, prefix, after, before)

    def put(self, item, collection="default") -> dict:
        return self._single(collection, create=True).put(item)

    def write_batch(self, ops, collection="default") -> dict:
        return self._single(collection, create=True).write_batch(ops)

    def compare_and_set(self, item, collection="default") -> dict:
        return self._single(collection, create=True).compare_and_set(item)

    def update(self, item, collection="default") -> dict:
        return self._single(collection).update(item)

    def delete_prefix(self, prefix, collection="default") -> int:
        return self._single(collection).delete_prefix(prefix)

    def delete_many(self, ids, collection="default") -> dict:
        return self._single(collection).delete_many(ids)

    def delete_where(self, where=None, prefix=None, after=None, before=None,
                     collection="default") -> int:
        return self._single(collection).delete_where(
            where, prefix, after, before
        )

    def delete_range(self, start=None, end=None, collection="default") -> int:
        return self._single(collection).delete_range(start, end)

    def delete(self, key, collection="default") -> bool:
        return self._single(collection).delete(key)

    def flush(self, collection=None) -> dict:
        with self._lock:
            targets = (
                list(self._stores.values())
                if collection is None
                else [self._single(collection)]
            )
            for backend in targets:
                backend.flush()
            return self.stats()

    def reset(self, collection=None) -> dict:
        with self._lock:
            if collection is None:
                for backend in list(self._stores.values()):
                    backend.reset()
            else:
                self._single(collection).reset()
            return self.stats()

    def verify(self, collection=None) -> dict:
        if collection is not None:
            return self._single(collection).verify()
        reports = {}
        for name, backend in sorted(self._stores.items()):
            if backend.store is None:
                continue
            reports[name] = backend.verify()
        default = reports.get(self.DEFAULT_COLLECTION)
        if default is None:
            default = self._stores[self.DEFAULT_COLLECTION].verify()
        return {
            **default,
            "ok": all(report["ok"] for report in reports.values()),
            "collections": [
                {"name": name, **report} for name, report in reports.items()
            ],
        }

    def backup(self, destination, collection=None) -> dict:
        if collection is not None:
            return self._single(collection).backup(destination)
        with self._lock:
            for backend in self._stores.values():
                if backend.store is not None:
                    backend.flush()
            if len(self._stores) == 1:
                return self._stores[self.DEFAULT_COLLECTION].backup(destination)
            target = Path(destination)
            buffer = io.BytesIO()
            with zipfile.ZipFile(
                buffer, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                for name, backend in sorted(self._stores.items()):
                    if backend.store is not None and backend.path.exists():
                        archive.write(backend.path, arcname=backend.path.name)
            data = buffer.getvalue()
            _atomic_write_bytes(target, data)
            return {
                "path": str(target),
                "bytes": len(data),
                "count": sum(
                    len(backend.store)
                    for backend in self._stores.values()
                    if backend.store is not None
                ),
                "dim": self.dim,
                "sha256": _sha256_file(target),
                "collections": [
                    {"name": name, "path": backend.path.name}
                    for name, backend in sorted(self._stores.items())
                    if backend.store is not None
                ],
            }

    def stats(self) -> dict:
        default = self._stores[self.DEFAULT_COLLECTION].stats()
        collections = []
        for name, backend in sorted(self._stores.items()):
            report = (
                default
                if name == self.DEFAULT_COLLECTION
                and backend is self._stores[self.DEFAULT_COLLECTION]
                else backend.stats()
            )
            collections.append(
                {
                    "name": name,
                    "count": report["count"],
                    "dim": report["dim"],
                    "compact": report["compact"],
                    "index": report["index"],
                    "nprobe": report["nprobe"],
                    "store": report["store"],
                    "path": report["path"],
                }
            )
        return {**default, "collections": collections}

    def healthy(self) -> bool:
        return all(backend.healthy() for backend in self._stores.values())

    def health_code(self) -> str | None:
        for backend in self._stores.values():
            code = backend.health_code()
            if code is not None:
                return code
        return None

    def health_error(self) -> str | None:
        for name, backend in self._stores.items():
            error = backend.health_error()
            if error is not None:
                return error if name == self.DEFAULT_COLLECTION else f"collection {name!r}: {error}"
        return None

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            for backend in self._stores.values():
                backend.close()

    def __enter__(self) -> "MyceliumBackend":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
