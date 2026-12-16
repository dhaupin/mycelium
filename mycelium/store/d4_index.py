"""D4-backed vector indexes.

``D4Index`` handles 4D vectors directly: each vector is quantized to a D4 cell,
and a query searches the query cell plus nearby cells (multi-probe), then
reranks the candidates exactly.

``D4PQIndex`` handles higher-dimensional vectors by splitting them into 4D
blocks (product quantization), quantizing each block to D4, and using one
inverted list per block. Queries vote across blocks and the top candidates are
reranked with the full vectors.
"""

from __future__ import annotations

from collections import Counter

import numpy as np

from ..lattice import d4
from . import l2


class D4Index:
    """Exact-reranked D4 cell index for 4D vectors."""

    def __init__(self, probes: float = 1.5):
        self.probes = probes
        self._kind = "d4"
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._cells: dict[tuple[int, ...], list[int]] = {}
        self._matrix: np.ndarray | None = None
        self.last_candidate_count = 0

    def __len__(self) -> int:
        return len(self._vectors)

    def add(self, vectors, payloads=None) -> "D4Index":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != 4:
            raise ValueError("D4Index expects an (N, 4) array")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        cells = d4.quantize_batch(array)
        for vector, payload, cell in zip(array, payloads, cells):
            key = tuple(int(c) for c in cell)
            self._cells.setdefault(key, []).append(len(self._vectors))
            self._vectors.append(np.asarray(vector, dtype=float))
            self._payloads.append(payload)
        self._matrix = None
        return self

    def _matrix_array(self) -> np.ndarray:
        if self._matrix is None:
            self._matrix = np.asarray(self._vectors)
        return self._matrix

    def search(self, query, k: int = 1, probes: float | None = None):
        """Return (ids, squared distances) for the nearest ``k`` vectors."""
        radius = self.probes if probes is None else probes
        cell = d4.nearest_d4(query)
        base = tuple(int(c) for c in cell)
        ids: list[int] = []
        for offset in d4.cell_offsets(radius):
            key = (
                base[0] + int(offset[0]),
                base[1] + int(offset[1]),
                base[2] + int(offset[2]),
                base[3] + int(offset[3]),
            )
            ids.extend(self._cells.get(key, ()))
        if not ids:
            self.last_candidate_count = 0
            return [], []
        ids = list(dict.fromkeys(ids))
        self.last_candidate_count = len(ids)
        vectors = self._matrix_array()[ids]
        positions, distances = l2.nearest(vectors, query, k)
        return [ids[i] for i in positions], distances

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        if not self._vectors:
            return None
        return {"type": self._kind, "probes": self.probes}

    def load_state(self, meta, arrays, vectors, payloads) -> "D4Index":
        self.probes = meta["probes"]
        self.add(np.asarray(vectors), list(payloads))
        return self

class D4ProductQuantizer:
    """Split a ``dim``-vector into 4D blocks and quantize each block to D4.

    With ``affine=True``, ``fit`` learns a per-block center and scalar scale.
    This is required for real embeddings: unscaled data often sits inside a
    single lattice cell, which makes the code nearly constant.
    """

    def __init__(self, dim: int, affine: bool = False, cell_scale: float = 1.0):
        if dim % 4:
            raise ValueError("dim must be a multiple of 4")
        self.dim = dim
        self.n_blocks = dim // 4
        self.affine = affine
        self.cell_scale = cell_scale
        self.center: np.ndarray | None = None
        self.scale: np.ndarray | None = None

    def fit(self, vectors) -> "D4ProductQuantizer":
        if not self.affine:
            return self
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 4)
        self.center = blocks.mean(axis=0)
        self.scale = np.maximum(blocks.std(axis=(0, 2)), 1e-9)
        return self

    def _prepare(self, blocks: np.ndarray) -> np.ndarray:
        if not self.affine:
            return blocks
        if self.center is None:
            raise RuntimeError("fit the quantizer before encoding")
        return (blocks - self.center) / (self.scale[:, None] * self.cell_scale)

    def encode(self, vector) -> tuple[int, ...]:
        blocks = np.asarray(vector, dtype=float).reshape(self.n_blocks, 4)
        quantized = d4.quantize_batch(self._prepare(blocks))
        return tuple(int(d4.encode(block)) for block in quantized)

    def encode_batch(self, vectors) -> np.ndarray:
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        blocks = array.reshape(len(array), self.n_blocks, 4)
        prepared = self._prepare(blocks)
        quantized = d4.quantize_batch(prepared.reshape(-1, 4))
        return d4.encode_batch(quantized).reshape(len(array), self.n_blocks)

    def decode(self, code) -> np.ndarray:
        if len(code) != self.n_blocks:
            raise ValueError("code length must equal the number of blocks")
        blocks = np.array([d4.decode(key).astype(float) for key in code])
        if self.affine:
            if self.center is None:
                raise RuntimeError("fit the quantizer before decoding")
            blocks = blocks * (self.scale[:, None] * self.cell_scale) + self.center
        return blocks.reshape(self.dim)

    def decode_batch(self, codes, dtype=np.float32) -> np.ndarray:
        """Decode a batch of D4 keys to vectors."""
        array = np.asarray(codes)
        if array.ndim != 2 or array.shape[1] != self.n_blocks:
            raise ValueError("codes must be (n, blocks)")
        dtype = np.dtype(dtype)
        points = np.empty((len(array), self.n_blocks, 4), dtype=dtype)
        cache: dict[int, np.ndarray] = {}
        chunk_rows = max(1, 2_000_000 // max(1, self.n_blocks))
        for start in range(0, len(array), chunk_rows):
            chunk = array[start : start + chunk_rows]
            unique, inverse = np.unique(chunk, return_inverse=True)
            if len(unique) * 4 < chunk.size:
                decoded = np.empty((len(unique), 4), dtype=dtype)
                for position, key in enumerate(unique.tolist()):
                    point = cache.get(key)
                    if point is None:
                        point = d4.decode(key).astype(dtype)
                        cache[key] = point
                    decoded[position] = point
                points[start : start + len(chunk)] = decoded[inverse].reshape(
                    len(chunk), self.n_blocks, 4
                )
                continue
            for row_index, row in enumerate(chunk.tolist(), start=start):
                for block_index, value in enumerate(row):
                    point = cache.get(value)
                    if point is None:
                        point = d4.decode(value).astype(dtype)
                        cache[value] = point
                    points[row_index, block_index] = point
        if self.affine:
            if self.center is None:
                raise RuntimeError("fit the quantizer before decoding")
            scale = (self.scale * self.cell_scale).astype(dtype)
            points = points * scale[None, :, None] + self.center.astype(dtype)[None, :, :]
        return points.reshape(len(array), self.dim)

    def reconstruction_mse(self, vectors) -> float:
        array = np.asarray(vectors, dtype=float)
        errors = [
            float(np.sum((v - self.decode(self.encode(v))) ** 2)) for v in array
        ]
        return float(np.mean(errors))


class D4PQIndex:
    """Product-quantized D4 index for vectors whose dimension is a multiple of 4.

    ``mode="adc"`` scans the decoded codes (standard asymmetric distance
    computation) and reranks the top candidates with the original vectors.
    ``mode="voting"`` uses the per-block inverted lists as a cheaper shortlist.
    """

    def __init__(
        self,
        dim: int,
        probes: float = 1.5,
        candidates: int = 300,
        affine: bool = True,
        cell_scale: float = 1.0,
    ):
        self.pq = D4ProductQuantizer(dim, affine=affine, cell_scale=cell_scale)
        self.probes = probes
        self.candidates = candidates
        self._kind = "d4pq"
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._codes: list = []
        self._decoded: list[np.ndarray] = []
        self._decoded_matrix: np.ndarray | None = None
        self._block_cells: list[dict[int, list[int]]] = [
            {} for _ in range(self.pq.n_blocks)
        ]
        self.last_candidate_count = 0
        self.last_scanned = 0

    def __len__(self) -> int:
        return len(self._vectors)

    def add(self, vectors, payloads=None) -> "D4PQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.pq.dim:
            raise ValueError(f"D4PQIndex expects an (N, {self.pq.dim}) array")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        if self.pq.affine and self.pq.center is None:
            self.pq.fit(array)
        codes = self.pq.encode_batch(array)
        decoded = self.pq.decode_batch(codes, dtype=float)
        for index, (row, vector, payload) in enumerate(
            zip(codes.tolist(), array, payloads), start=len(self._vectors)
        ):
            code = tuple(int(value) for value in row)
            self._codes.append(code)
            for block, key in enumerate(code):
                self._block_cells[block].setdefault(key, []).append(index)
            self._vectors.append(np.asarray(vector, dtype=float))
            self._payloads.append(payload)
        self._decoded.extend(decoded)
        self._decoded_matrix = None
        return self

    def _decoded_array(self) -> np.ndarray:
        if self._decoded_matrix is None:
            self._decoded_matrix = np.asarray(self._decoded)
        return self._decoded_matrix

    def search(
        self,
        query,
        k: int = 1,
        probes: float | None = None,
        candidates: int | None = None,
        mode: str = "adc",
    ):
        if mode == "voting":
            return self._search_voting(query, k, probes, candidates)
        if mode != "adc":
            raise ValueError("mode must be 'adc' or 'voting'")

        limit = self.candidates if candidates is None else candidates
        query_array = np.asarray(query, dtype=float)
        decoded = self._decoded_array()
        top, _ = l2.nearest(decoded, query_array, limit)
        self.last_candidate_count = len(top)
        self.last_scanned = len(decoded)
        if len(top) == 0:
            return [], []
        vectors = np.asarray([self._vectors[i] for i in top])
        positions, distances = l2.nearest(vectors, query_array, k)
        return [int(top[i]) for i in positions], distances

    def _search_voting(self, query, k, probes, candidates):
        radius = self.probes if probes is None else probes
        limit = self.candidates if candidates is None else candidates
        blocks = np.asarray(query, dtype=float).reshape(self.pq.n_blocks, 4)
        query_cells = d4.quantize_batch(blocks)
        offsets = d4.cell_offsets(radius)

        votes: Counter[int] = Counter()
        for block in range(self.pq.n_blocks):
            base = query_cells[block]
            for offset in offsets:
                key = int(d4.encode(base + offset))
                for index in self._block_cells[block].get(key, ()):
                    votes[index] += 1

        self.last_candidate_count = len(votes)
        self.last_scanned = len(self._vectors)
        if not votes:
            return [], []
        top = [index for index, _ in votes.most_common(limit)]
        vectors = np.asarray([self._vectors[i] for i in top])
        positions, distances = l2.nearest(vectors, query, k)
        return [top[i] for i in positions], distances

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        if not self._vectors:
            return None
        state = {
            "type": self._kind,
            "probes": self.probes,
            "candidates": self.candidates,
            "affine": self.pq.affine,
            "cell_scale": self.pq.cell_scale,
            "codes": np.asarray(self._codes, dtype=np.int64),
        }
        if self.pq.center is not None:
            state["center"] = self.pq.center
            state["scale"] = self.pq.scale
        return state

    def load_state(self, meta, arrays, vectors, payloads) -> "D4PQIndex":
        self.probes = meta["probes"]
        self.candidates = meta["candidates"]
        self.pq.affine = meta["affine"]
        self.pq.cell_scale = meta["cell_scale"]
        if self.pq.affine:
            self.pq.center = np.asarray(arrays["center"], dtype=float)
            self.pq.scale = np.asarray(arrays["scale"], dtype=float)
        codes = np.asarray(arrays["codes"])
        self._codes = [tuple(int(value) for value in row) for row in codes]
        self._vectors = [np.asarray(vector, dtype=float) for vector in vectors]
        self._payloads = list(payloads)
        self._decoded = list(self.pq.decode_batch(codes, dtype=float))
        self._block_cells = [{} for _ in range(self.pq.n_blocks)]
        for index, code in enumerate(self._codes):
            for block, key in enumerate(code):
                self._block_cells[block].setdefault(key, []).append(index)
        self._decoded_matrix = None
        return self
