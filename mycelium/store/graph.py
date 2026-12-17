"""Optional HNSW graph index backed by faiss.

The graph lane is an optional accelerator. Importing :mod:`mycelium` never
imports faiss; constructing a graph index raises a clear error when the extra
is missing. The default lane remains packed-residual-e8.
"""

from __future__ import annotations

import numpy as np


def _faiss():
    try:
        import faiss
    except ImportError as error:  # pragma: no cover - exercised without the extra
        raise ImportError(
            "the graph index requires faiss-cpu; install mycelium-db[graph]"
        ) from error
    return faiss


class GraphIndex:
    """HNSW graph search over the original float32 vectors."""

    def __init__(
        self,
        dim: int,
        m: int = 16,
        ef_construction: int = 200,
        ef_search: int = 128,
        **kwargs,
    ):
        if kwargs:
            unknown = ", ".join(sorted(kwargs))
            raise TypeError(f"unexpected graph index option(s): {unknown}")
        if dim <= 0:
            raise ValueError("dim must be positive")
        if int(m) <= 0 or int(ef_construction) <= 0 or int(ef_search) <= 0:
            raise ValueError("m, ef_construction, and ef_search must be positive")
        self.dim = dim
        self.m = int(m)
        self.ef_construction = int(ef_construction)
        self.ef_search = int(ef_search)
        self._index = None
        self._length = 0
        self._payloads: list = []
        self.last_timing: dict[str, float] = {}

    def __len__(self) -> int:
        return self._length

    def _ensure(self) -> None:
        if self._index is not None:
            return
        faiss = _faiss()
        self._index = faiss.IndexHNSWFlat(self.dim, self.m)
        self._index.hnsw.efConstruction = self.ef_construction
        self._index.hnsw.efSearch = self.ef_search

    def fit(self, vectors) -> "GraphIndex":
        self._ensure()
        return self

    def add(self, vectors, payloads=None, _copy=True, keep_vectors=True) -> "GraphIndex":
        array = np.asarray(vectors, dtype=np.float32)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if not len(array):
            return self
        self._ensure()
        self._index.add(np.ascontiguousarray(array, dtype=np.float32))
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        self._payloads.extend(payloads)
        self._length += len(array)
        return self

    def add_matrix(self, matrix, payloads=None, *, keep_vectors=True) -> "GraphIndex":
        return self.add(matrix, payloads, _copy=False, keep_vectors=keep_vectors)

    def warm(self) -> None:
        if self._index is not None:
            self._index.hnsw.efSearch = self.ef_search

    def set_vector_rows(self, rows) -> None:
        return None

    def search(self, query, k: int = 1, **kwargs):
        if self._index is None or not self._length:
            return [], []
        self._index.hnsw.efSearch = int(kwargs.get("ef_search", self.ef_search))
        distances, ids = self._index.search(
            np.asarray(query, dtype=np.float32).reshape(1, -1), int(k)
        )
        keep = [position for position, value in enumerate(ids[0]) if value >= 0]
        return [int(ids[0][position]) for position in keep], [
            float(distances[0][position]) for position in keep
        ]

    def search_batch(self, queries, k: int = 1, **kwargs):
        if self._index is None or not self._length:
            return [([], []) for _ in queries]
        self._index.hnsw.efSearch = int(kwargs.get("ef_search", self.ef_search))
        matrix = np.ascontiguousarray(np.asarray(queries, dtype=np.float32))
        if not len(matrix):
            return []
        distances, ids = self._index.search(matrix, int(k))
        results = []
        for row in range(len(matrix)):
            keep = [position for position, value in enumerate(ids[row]) if value >= 0]
            results.append(
                (
                    [int(ids[row][position]) for position in keep],
                    [float(distances[row][position]) for position in keep],
                )
            )
        return results

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        if self._index is None or not self._length:
            return None
        faiss = _faiss()
        blob = np.asarray(faiss.serialize_index(self._index), dtype=np.uint8)
        return {
            "type": "graph",
            "m": self.m,
            "ef_construction": self.ef_construction,
            "ef_search": self.ef_search,
            "index_blob": blob,
        }

    def load_state(self, meta, arrays, vectors, payloads) -> "GraphIndex":
        self.m = int(meta.get("m", self.m))
        self.ef_construction = int(meta.get("ef_construction", self.ef_construction))
        self.ef_search = int(meta.get("ef_search", self.ef_search))
        self._payloads = list(payloads)
        blob = arrays.get("index_blob")
        if blob is not None:
            faiss = _faiss()
            self._index = faiss.deserialize_index(
                np.asarray(blob, dtype=np.uint8)
            )
            if int(self._index.d) != self.dim:
                raise ValueError("graph index dimension does not match the store")
            if int(self._index.ntotal) != len(payloads):
                raise ValueError("graph index size does not match the record count")
            self._length = len(payloads)
            return self
        self._length = 0
        self._index = None
        if len(vectors):
            self.fit(vectors)
            self.add(vectors, payloads)
        return self
