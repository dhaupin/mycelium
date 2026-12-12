"""IVF coarse quantizer for D4 product quantization.

A k-means coarse quantizer assigns each vector to one cell. Search scans only
the ``nprobe`` nearest cells with D4-PQ ADC, then reranks exactly. This is what
makes high-dimensional search sublinear: flat ADC scans every code.
"""

from __future__ import annotations

import numpy as np

from . import l2
from .d4_index import D4ProductQuantizer


def kmeans(
    data, k: int, seed: int = 0, max_iter: int = 25, tol: float = 1e-4
) -> np.ndarray:
    """Deterministic k-means++ / Lloyd. Returns ``(k, dim)`` centroids."""
    array = np.asarray(data, dtype=float)
    n = len(array)
    if k <= 0 or k > n:
        raise ValueError("k must be between 1 and the number of points")
    rng = np.random.default_rng(seed)

    centers = np.empty((k, array.shape[1]), dtype=float)
    centers[0] = array[rng.integers(n)]
    closest = np.sum((array - centers[0]) ** 2, axis=1)
    for i in range(1, k):
        total = float(closest.sum())
        if total <= 0:
            pick = int(rng.integers(n))
        else:
            pick = int(rng.choice(n, p=closest / total))
        centers[i] = array[pick]
        closest = np.minimum(
            closest, np.sum((array - centers[i]) ** 2, axis=1)
        )

    for _ in range(max_iter):
        distances = (
            np.sum(array**2, axis=1)[:, None]
            - 2.0 * array @ centers.T
            + np.sum(centers**2, axis=1)[None, :]
        )
        labels = np.argmin(distances, axis=1)
        updated = np.empty_like(centers)
        for j in range(k):
            members = array[labels == j]
            updated[j] = (
                members.mean(axis=0) if len(members) else array[rng.integers(n)]
            )
        shift = float(np.sum((updated - centers) ** 2))
        centers = updated
        if shift <= tol:
            break
    return centers


class D4IVFPQIndex:
    """D4-PQ with a k-means inverted-file coarse quantizer."""

    def __init__(
        self,
        dim: int,
        nlist: int = 32,
        nprobe: int = 4,
        candidates: int = 300,
        affine: bool = True,
        seed: int = 0,
        train_sample: int = 10000,
        quantizer=None,
    ):
        self.pq = (
            quantizer if quantizer is not None else D4ProductQuantizer(dim, affine=affine)
        )
        self.dim = dim
        self._kind = "ivf"
        self.nlist = nlist
        self.nprobe = nprobe
        self.candidates = candidates
        self.seed = seed
        self.train_sample = train_sample
        self.centroids: np.ndarray | None = None
        self._lists: list[list[int]] = []
        self._labels: list[int] = []
        self._vector_chunks: list[np.ndarray] = []
        self._decoded_chunks: list[np.ndarray] = []
        self._length = 0
        self._payloads: list = []
        self._codes: list[tuple[int, ...]] = []
        self._matrix: np.ndarray | None = None
        self._decoded_matrix: np.ndarray | None = None
        self.last_scanned = 0
        self.last_candidate_count = 0

    def __len__(self) -> int:
        return self._length

    def _sample(self, array: np.ndarray) -> np.ndarray:
        if len(array) <= self.train_sample:
            return array
        rng = np.random.default_rng(self.seed)
        pick = rng.choice(len(array), self.train_sample, replace=False)
        return array[pick]

    def fit(self, vectors) -> "D4IVFPQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        sample = self._sample(array)
        self.centroids = kmeans(sample, self.nlist, seed=self.seed)
        labels = self._assign(sample)
        self.pq.fit(sample - self.centroids[labels])
        self._lists = [[] for _ in range(self.nlist)]
        self._labels = []
        return self

    def _assign(self, array: np.ndarray) -> np.ndarray:
        distances = (
            np.sum(array**2, axis=1)[:, None]
            - 2.0 * array @ self.centroids.T
            + np.sum(self.centroids**2, axis=1)[None, :]
        )
        return np.argmin(distances, axis=1)

    def add(self, vectors, payloads=None) -> "D4IVFPQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if self.centroids is None:
            self.fit(array)
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        labels = self._assign(array)
        vector_chunk = np.array(array, dtype=float, copy=True)
        decoded_chunk = np.empty_like(vector_chunk)
        for offset, (vector, payload, label) in enumerate(
            zip(vector_chunk, payloads, labels)
        ):
            index = self._length + offset
            centroid = self.centroids[int(label)]
            code = self.pq.encode(vector - centroid)
            self._codes.append(code)
            decoded_chunk[offset] = centroid + self.pq.decode(code)
            self._payloads.append(payload)
            self._lists[int(label)].append(index)
            self._labels.append(int(label))
        self._vector_chunks.append(vector_chunk)
        self._decoded_chunks.append(decoded_chunk)
        self._length += len(vector_chunk)
        self._matrix = None
        self._decoded_matrix = None
        return self

    def _matrix_array(self) -> np.ndarray:
        if self._matrix is None:
            self._matrix = (
                self._vector_chunks[0]
                if len(self._vector_chunks) == 1
                else np.concatenate(self._vector_chunks, axis=0)
            )
            self._vector_chunks = [self._matrix]
        return self._matrix

    def _decoded_array(self) -> np.ndarray:
        if self._decoded_matrix is None:
            self._decoded_matrix = (
                self._decoded_chunks[0]
                if len(self._decoded_chunks) == 1
                else np.concatenate(self._decoded_chunks, axis=0)
            )
            self._decoded_chunks = [self._decoded_matrix]
        return self._decoded_matrix

    def search(self, query, k: int = 1, nprobe: int | None = None, candidates: int | None = None):
        if self.centroids is None:
            raise RuntimeError("fit or add vectors before searching")
        probes = self.nprobe if nprobe is None else nprobe
        limit = self.candidates if candidates is None else candidates
        query_array = np.asarray(query, dtype=float)

        centroid_distances = np.sum(
            (self.centroids - query_array) ** 2, axis=1
        )
        cells = np.argsort(centroid_distances)[:probes]
        ids: list[int] = []
        for cell in cells:
            ids.extend(self._lists[int(cell)])
        self.last_scanned = len(ids)
        if not ids:
            self.last_candidate_count = 0
            return [], []

        decoded = self._decoded_array()[ids]
        top, _ = l2.nearest(decoded, query_array, limit)
        self.last_candidate_count = len(top)
        candidate_ids = [ids[i] for i in top]
        vectors = self._matrix_array()[candidate_ids]
        positions, distances = l2.nearest(vectors, query_array, k)
        return [int(candidate_ids[i]) for i in positions], distances

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        if self.centroids is None or not self._length:
            return None
        state = {
            "type": self._kind,
            "nlist": self.nlist,
            "nprobe": self.nprobe,
            "candidates": self.candidates,
            "affine": self.pq.affine,
            "cell_scale": self.pq.cell_scale,
            "centroids": self.centroids,
            "codes": np.asarray(self._codes, dtype=np.int64),
            "labels": np.asarray(self._labels, dtype=np.int32),
        }
        if self.pq.center is not None:
            state["center"] = self.pq.center
            state["scale"] = self.pq.scale
        return state

    def load_state(self, meta, arrays, vectors, payloads) -> "D4IVFPQIndex":
        self.nlist = meta["nlist"]
        self.nprobe = meta["nprobe"]
        self.candidates = meta["candidates"]
        self.pq.affine = meta["affine"]
        self.pq.cell_scale = meta["cell_scale"]
        if self.pq.affine:
            self.pq.center = np.asarray(arrays["center"], dtype=float)
            self.pq.scale = np.asarray(arrays["scale"], dtype=float)
        self.centroids = np.asarray(arrays["centroids"], dtype=float)
        codes = arrays["codes"]
        if codes.ndim == 2:
            self._codes = [tuple(int(value) for value in row) for row in codes]
        else:
            self._codes = [
                tuple(tuple(int(value) for value in block) for block in row)
                for row in codes
            ]
        self._labels = [int(value) for value in arrays["labels"]]
        vector_chunk = np.array(vectors, dtype=float, copy=True)
        decoded_chunk = np.empty_like(vector_chunk)
        for offset, (code, label) in enumerate(zip(self._codes, self._labels)):
            decoded_chunk[offset] = self.centroids[label] + self.pq.decode(code)
        self._vector_chunks = [vector_chunk]
        self._decoded_chunks = [decoded_chunk]
        self._length = len(vector_chunk)
        self._payloads = list(payloads)
        self._lists = [[] for _ in range(self.nlist)]
        for index, label in enumerate(self._labels):
            self._lists[label].append(index)
        self._matrix = None
        self._decoded_matrix = None
        return self
