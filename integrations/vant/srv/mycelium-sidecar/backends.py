"""Backend for the Mycelium sidecar.

One ``MyceliumKV`` per sidecar. The backend owns the same exclusive
``<path>.lock`` as ``MyceliumDB``, so a second sidecar or database writer on the
same path is refused with ``DatabaseLockedError``. Vectors arrive as JSON float
arrays; payloads carry the document text and metadata so search results are
self-contained. The store uses compact snapshots when the dimension is a
multiple of 8.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path

import numpy as np

_REPO_ROOT = Path(__file__).resolve().parents[4]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from mycelium.store import MyceliumKV
from mycelium.store.locking import DatabaseLockedError, FileLock

MAX_TOP_K = 1000


class SidecarRequestError(ValueError):
    """A malformed client request; the server maps it to HTTP 400."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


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


class MyceliumBackend:
    def __init__(self, path, dim: int | None = None, compact: bool = True):
        self.path = Path(path)
        self.dim = dim
        self.compact = compact
        self.store: MyceliumKV | None = None
        self._lock = threading.RLock()
        self._file_lock: FileLock | None = None
        self._closed = False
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
            self.store = MyceliumKV.load(
                self.path, fsync=False, auto_flush=False
            )
            self.dim = self.store.dim
            self.compact = self.store.compact
        elif self.dim:
            self._create(self.dim)
            wal = Path(str(self.path) + ".wal")
            if wal.exists() and wal.stat().st_size:
                self.store._replay_log()

    def _create(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("dim must be positive")
        compact = bool(self.compact and dim % 8 == 0)
        self.store = MyceliumKV(
            dim,
            index="flat",
            compact=compact,
            path=self.path,
            auto_flush=False,
            fsync=False,
        )
        self.dim = dim
        self.compact = compact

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

    def search(self, vector, top_k: int = 5) -> list[dict]:
        top_k = normalize_top_k(top_k)
        with self._lock:
            self._require_lock()
            query = self._search_vector(vector)
            if self.store is None:
                return []
            query_norm = float(np.linalg.norm(query))
            results = []
            for match in self.store.nearest(query, k=top_k):
                payload = match.payload or {}
                stored, _ = self.store.get(match.key)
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
                        "distance": round(float(match.distance), 6),
                    }
                )
            return results

    def delete(self, key: str) -> bool:
        with self._lock:
            self._require_lock()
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
            return self.stats()

    def reset(self) -> dict:
        with self._lock:
            self._require_lock()
            dim = self.store.dim if self.store is not None else self.dim
            self.store = None
            self.path.unlink(missing_ok=True)
            Path(str(self.path) + ".wal").unlink(missing_ok=True)
            if dim:
                self._create(dim)
            return self.stats()

    def stats(self) -> dict:
        with self._lock:
            size = self.path.stat().st_size if self.path.exists() else 0
            wal = Path(str(self.path) + ".wal")
            wal_size = wal.stat().st_size if wal.exists() else 0
            return {
                "count": len(self.store) if self.store is not None else 0,
                "dim": self.store.dim if self.store is not None else self.dim,
                "compact": (
                    self.store.compact if self.store is not None else self.compact
                ),
                "snapshot_mb": round(size / 1e6, 3),
                "wal_mb": round(wal_size / 1e6, 3),
                "path": str(self.path),
                "locked": self._file_lock is not None and self._file_lock.held,
                "readonly": False,
            }

    def healthy(self) -> bool:
        return (
            not self._closed
            and self._file_lock is not None
            and self._file_lock.held
        )

    def health_error(self) -> str | None:
        if self._closed:
            return "backend is closed"
        if self._file_lock is None or not self._file_lock.held:
            return f"database is locked by another process: {self.lock_path}"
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

    def __enter__(self) -> "MyceliumBackend":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
