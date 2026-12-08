"""Backend for the Mycelium sidecar.

One ``MyceliumKV`` per sidecar. Vectors arrive as JSON float arrays; payloads
carry the document text and metadata so search results are self-contained.
The store uses compact snapshots when the dimension is a multiple of 8.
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


class MyceliumBackend:
    def __init__(self, path, dim: int | None = None, compact: bool = True):
        self.path = Path(path)
        self.dim = dim
        self.compact = compact
        self.store: MyceliumKV | None = None
        self._lock = threading.RLock()
        self.open()

    def open(self) -> None:
        if self.path.exists():
            self.store = MyceliumKV.load(self.path, fsync=False)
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

    def index(self, items) -> dict:
        if not isinstance(items, list) or not items:
            raise ValueError("items must be a non-empty list")
        with self._lock:
            dim = len(items[0].get("vector") or [])
            self._ensure(dim)
            keys = []
            vectors = []
            payloads = []
            for item in items:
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
        with self._lock:
            if self.store is None:
                return []
            query = np.asarray(vector, dtype=float)
            if query.shape != (self.store.dim,):
                raise ValueError(
                    f"query must be {self.store.dim}D, got {query.shape[0]}D"
                )
            top_k = max(1, min(int(top_k), 1000))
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
            if self.store is None:
                return False
            try:
                self.store.delete(str(key))
            except KeyError:
                return False
            return True

    def flush(self) -> dict:
        with self._lock:
            if self.store is not None:
                self.store.save(self.path)
            return self.stats()

    def reset(self) -> dict:
        with self._lock:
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
            }

    def healthy(self) -> bool:
        return True
