"""IVF coarse quantizer for D4 product quantization.

A k-means coarse quantizer assigns each vector to one cell. Search scans only
the ``nprobe`` nearest cells with D4-PQ ADC, then reranks exactly. This is what
makes high-dimensional search sublinear: flat ADC scans every code.
"""

from __future__ import annotations

import time

import numpy as np

from . import l2, native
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


Q8_MIN_ROWS = 4096
RANGE_SCAN_MIN_ROWS = 8192


class D4IVFPQIndex:
    """D4-PQ with a k-means inverted-file coarse quantizer."""

    code_dtype = np.int64

    @staticmethod
    def _smallest_int_dtype(max_abs: int) -> np.dtype:
        for dtype in (np.int8, np.int16, np.int32, np.int64):
            if max_abs <= int(np.iinfo(dtype).max):
                return np.dtype(dtype)
        return np.dtype(np.int64)

    def _ensure_code_dtype(self, target) -> None:
        target = np.dtype(target)
        if target.itemsize > np.dtype(self.code_dtype).itemsize:
            self._code_chunks = [chunk.astype(target) for chunk in self._code_chunks]
            self.code_dtype = target

    def _promote_codes(self, codes: np.ndarray) -> np.ndarray:
        if not codes.size:
            return codes
        max_abs = int(np.max(np.abs(codes.astype(np.int64))))
        target = self._smallest_int_dtype(max_abs)
        self._ensure_code_dtype(target)
        if codes.dtype != np.dtype(self.code_dtype):
            codes = codes.astype(self.code_dtype)
        return codes

    def __init__(
        self,
        dim: int,
        nlist: int = 32,
        nprobe: int = 4,
        candidates: int = 300,
        affine: bool = True,
        seed: int = 0,
        train_sample: int = 10000,
        adaptive_nprobe: float | None = None,
        adaptive_extra: int = 2,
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
        if adaptive_nprobe is not None and float(adaptive_nprobe) <= 0:
            raise ValueError("adaptive_nprobe must be positive or None")
        self.adaptive_nprobe = adaptive_nprobe
        self.adaptive_extra = max(1, int(adaptive_extra))
        self.centroids: np.ndarray | None = None
        self._list_arrays: list[np.ndarray | None] = []
        self._list_offsets: np.ndarray | None = None
        self._list_ids: np.ndarray | None = None
        self._decoded_order: np.ndarray | None = None
        self._decoded_norms: np.ndarray | None = None
        self._decoded_q8: np.ndarray | None = None
        self._decoded_scale: np.ndarray | None = None
        self._decoded_released = False
        self._labels: list[int] = []
        self._vector_chunks: list[np.ndarray] = []
        self._vector_rows: list[np.ndarray] | None = None
        self._decoded_chunks: list[np.ndarray] = []
        self._length = 0
        self._payloads: list = []
        self._code_chunks: list[np.ndarray] = []
        self._matrix: np.ndarray | None = None
        self._decoded_matrix: np.ndarray | None = None
        self.last_scanned = 0
        self.last_candidate_count = 0
        self.last_timing: dict[str, float] = {}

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
        self._list_arrays = [None] * self.nlist
        self._list_offsets = None
        self._list_ids = None
        self._decoded_order = None
        self._decoded_norms = None
        self._decoded_q8 = None
        self._decoded_scale = None
        self._decoded_released = False
        self._labels = []
        self._vector_rows = None
        return self

    def _assign(self, array: np.ndarray) -> np.ndarray:
        distances = (
            np.sum(array**2, axis=1)[:, None]
            - 2.0 * array @ self.centroids.T
            + np.sum(self.centroids**2, axis=1)[None, :]
        )
        return np.argmin(distances, axis=1)

    def add(
        self,
        vectors,
        payloads=None,
        _copy=True,
        keep_vectors: bool = True,
    ) -> "D4IVFPQIndex":
        array = np.asarray(vectors, dtype=float)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if self.centroids is None:
            self.fit(array)
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        if not len(array):
            return self
        if self._decoded_released:
            self._decoded_order = None
            self._ensure_decoded_chunks()
        labels = self._assign(array)
        vector_chunk = np.array(array, dtype=float, copy=_copy)
        codes_chunk = self._encode_chunk(vector_chunk, labels)
        decoded_chunk = (
            self.centroids[labels].astype(np.float32)
            + self.pq.decode_batch(codes_chunk)
        )
        self._payloads.extend(payloads)
        self._labels.extend(labels.tolist())
        self._code_chunks.append(codes_chunk)
        if keep_vectors and self._vector_rows is None:
            self._vector_chunks.append(vector_chunk)
        self._decoded_chunks.append(decoded_chunk)
        self._list_arrays = [None] * self.nlist
        self._list_offsets = None
        self._list_ids = None
        self._decoded_order = None
        self._decoded_norms = None
        self._decoded_q8 = None
        self._decoded_scale = None
        self._decoded_released = False
        self._length += len(vector_chunk)
        self._matrix = None
        self._decoded_matrix = None
        return self

    def add_matrix(
        self,
        matrix,
        payloads=None,
        *,
        keep_vectors: bool = True,
    ) -> "D4IVFPQIndex":
        """Add an owned matrix without copying it again.

        ``keep_vectors=False`` is for a caller that keeps its own row matrix
        and will call :meth:`set_vector_rows` before searching. It avoids a
        second retained copy during a large build.
        """
        return self.add(
            matrix,
            payloads,
            _copy=False,
            keep_vectors=keep_vectors,
        )

    def _encode_chunk(self, vectors, labels) -> np.ndarray:
        if not len(vectors):
            return np.empty((0, self.pq.n_blocks), dtype=self.code_dtype)
        encode_batch = getattr(self.pq, "encode_batch", None)
        if encode_batch is None:
            first = self.pq.encode(vectors[0] - self.centroids[int(labels[0])])
            shape = (len(vectors), *np.shape(first))
            codes = np.empty(shape, dtype=self.code_dtype)
            codes[0] = first
            for offset in range(1, len(vectors)):
                codes[offset] = self.pq.encode(
                    vectors[offset] - self.centroids[int(labels[offset])]
                )
            return self._promote_codes(codes)
        batch_size = 8192
        codes = None
        for start in range(0, len(vectors), batch_size):
            end = min(start + batch_size, len(vectors))
            shifted = vectors[start:end] - self.centroids[labels[start:end]]
            batch = encode_batch(shifted)
            max_abs = (
                int(np.max(np.abs(batch.astype(np.int64)))) if batch.size else 0
            )
            self._ensure_code_dtype(self._smallest_int_dtype(max_abs))
            if codes is None:
                codes = np.empty(
                    (len(vectors), *batch.shape[1:]), dtype=self.code_dtype
                )
            elif codes.dtype != np.dtype(self.code_dtype):
                widened = np.empty(
                    (len(vectors), *batch.shape[1:]), dtype=self.code_dtype
                )
                widened[:start] = codes[:start]
                codes = widened
            codes[start:end] = batch
        return self._promote_codes(codes)

    def _ensure_list_csr(self) -> None:
        """Build the CSR posting lists once; this is the portable index state."""
        if self._list_offsets is not None and self._list_ids is not None:
            return
        labels = np.asarray(self._labels, dtype=np.int64)
        if len(labels) != self._length:
            raise RuntimeError("IVF labels do not match the index length")
        counts = np.bincount(labels, minlength=self.nlist)
        offsets = np.empty(self.nlist + 1, dtype=np.int64)
        offsets[0] = 0
        np.cumsum(counts, out=offsets[1:])
        self._list_offsets = offsets
        self._list_ids = np.argsort(labels, kind="stable").astype(np.int64, copy=False)

    @staticmethod
    def _validate_list_csr(offsets, ids, nlist: int, length: int) -> tuple[np.ndarray, np.ndarray]:
        offsets = np.asarray(offsets, dtype=np.int64)
        ids = np.asarray(ids, dtype=np.int64)
        if offsets.shape != (nlist + 1,) or ids.shape != (length,):
            raise ValueError("IVF list CSR shape mismatch")
        if offsets[0] != 0 or offsets[-1] != length:
            raise ValueError("IVF list CSR bounds mismatch")
        if np.any(np.diff(offsets) < 0):
            raise ValueError("IVF list CSR offsets must be monotonic")
        if length and (ids.min() < 0 or ids.max() >= length):
            raise ValueError("IVF list CSR id is outside the index")
        if len(np.unique(ids)) != length:
            raise ValueError("IVF list CSR ids must be a permutation")
        return offsets, ids

    def _ensure_decoded_chunks(self) -> None:
        if self._decoded_chunks:
            return
        if not self._length:
            self._decoded_chunks = [np.empty((0, self.dim), dtype=np.float32)]
            return
        codes = (
            self._code_chunks[0]
            if len(self._code_chunks) == 1
            else np.concatenate(self._code_chunks, axis=0)
        )
        labels = np.asarray(self._labels, dtype=np.int64)
        assert self.centroids is not None
        decoded = self.centroids[labels].astype(np.float32) + self.pq.decode_batch(
            codes
        )
        if self._decoded_order is not None:
            decoded = decoded[self._decoded_order]
        self._decoded_chunks = [decoded]
        self._decoded_matrix = decoded
        self._decoded_norms = None
        self._decoded_released = False

    def _release_decoded(self) -> None:
        if self._decoded_q8 is None or not self._decoded_chunks:
            return
        self._decoded_chunks = []
        self._decoded_matrix = None
        self._decoded_norms = None
        self._decoded_released = True

    def _ensure_decoded_order(self) -> None:
        """Reorder decoded rows by cell so selected cells are contiguous."""
        self._ensure_list_csr()
        if self._decoded_order is not None:
            return
        assert self._list_ids is not None
        self._ensure_decoded_chunks()
        if not self._decoded_chunks or not len(self._decoded_chunks[0]):
            self._decoded_order = np.empty(0, dtype=np.int64)
            return
        matrix = (
            self._decoded_chunks[0]
            if len(self._decoded_chunks) == 1
            else np.concatenate(self._decoded_chunks, axis=0)
        )
        self._decoded_chunks = [matrix[self._list_ids]]
        self._decoded_matrix = self._decoded_chunks[0]
        self._decoded_order = self._list_ids
        self._decoded_norms = None
        self._decoded_q8 = None
        self._decoded_scale = None
        self._decoded_released = False

    def _ensure_decoded_norms(self) -> np.ndarray:
        if self._decoded_norms is None:
            self._ensure_decoded_order()
            matrix = self._decoded_chunks[0]
            self._decoded_norms = np.einsum("ij,ij->i", matrix, matrix)
        return self._decoded_norms

    @staticmethod
    def _range_ids(ranges, positions) -> np.ndarray:
        starts = np.fromiter(
            (start for start, _ in ranges), dtype=np.int64, count=len(ranges)
        )
        ends = np.fromiter(
            (end for _, end in ranges), dtype=np.int64, count=len(ranges)
        )
        offsets = np.empty(len(ranges) + 1, dtype=np.int64)
        offsets[0] = 0
        np.cumsum(ends - starts, out=offsets[1:])
        which = np.searchsorted(offsets[1:], positions, side="right")
        return starts[which] + positions - offsets[which]

    def _ensure_q8(self) -> None:
        """Quantize the decoded matrix once; rerank still uses exact vectors."""
        if (
            self._decoded_q8 is not None
            or len(self) < Q8_MIN_ROWS
            or not native.supports_i8_subset()
        ):
            return
        self._ensure_decoded_order()
        self._ensure_decoded_chunks()
        matrix = self._decoded_chunks[0]
        quantized = native.quantize_i8(matrix) if native.supports_i8_quantize() else None
        if quantized is not None:
            self._decoded_q8, self._decoded_scale = quantized
            self._release_decoded()
            return
        scale = np.abs(matrix).max(axis=0).astype(np.float32) / 127.0
        scale[scale == 0] = 1.0
        self._decoded_q8 = np.clip(
            np.rint(matrix / scale), -127, 127
        ).astype(np.int8)
        self._decoded_scale = scale
        self._release_decoded()

    def warm(self) -> None:
        self._ensure_decoded_order()
        self._ensure_q8()

    def _cell_positions(self, cells) -> list[tuple[int, int]]:
        self._ensure_list_csr()
        assert self._list_offsets is not None
        return [
            (
                int(self._list_offsets[int(cell)]),
                int(self._list_offsets[int(cell) + 1]),
            )
            for cell in cells
        ]

    @staticmethod
    def _range_id_array(ranges, cache=None) -> np.ndarray:
        """Return concatenated row ids for cell ranges, optionally cached."""
        key = tuple((int(start), int(end)) for start, end in ranges)
        if cache is not None:
            found = cache.get(key)
            if found is not None:
                return found
        ids = (
            np.concatenate(
                [np.arange(start, end, dtype=np.int64) for start, end in ranges]
            )
            if ranges
            else np.empty(0, dtype=np.int64)
        )
        if cache is not None:
            cache[key] = ids
        return ids

    def _route_cells(self, centroid_distances, probes: int, nprobe) -> np.ndarray:
        """Choose cells for one query with the same adaptive rule as search()."""
        order = np.argsort(centroid_distances)
        if (
            nprobe is None
            and self.adaptive_nprobe is not None
            and len(order) > probes
        ):
            near = max(float(centroid_distances[order[0]]), 1e-12)
            edge = float(centroid_distances[order[probes]])
            if edge <= near * float(self.adaptive_nprobe):
                probes = min(self.nlist, probes + self.adaptive_extra)
        return order[:probes]

    def _scan_sorted(
        self, matrix, ranges, query, limit: int, q8=None, scale=None, ids_cache=None
    ):
        if q8 is not None and scale is not None:
            ids = self._range_id_array(ranges, ids_cache)
            positions, distances = l2.nearest_subset_i8_arrays(
                q8, scale, ids, query, limit
            )
            return ids[positions], distances
        if sum(end - start for start, end in ranges) >= RANGE_SCAN_MIN_ROWS:
            norms = self._ensure_decoded_norms()
            positions, distances = l2.nearest_ranges_arrays(
                self._decoded_chunks[0], ranges, query, limit, norms
            )
            return self._range_ids(ranges, positions), distances
        ids = self._range_id_array(ranges, ids_cache)
        positions, distances = l2.nearest_subset_arrays(
            matrix, ids, query, limit
        )
        return ids[positions], distances

    @staticmethod
    def _scan_chunks(chunks, ids, query, limit: int):
        """Scan selected rows chunk by chunk, returning global candidate ids."""
        wanted = np.asarray(ids, dtype=np.int64)
        if len(chunks) == 1:
            positions, found = l2.nearest_subset(chunks[0], wanted, query, limit)
            return [int(wanted[position]) for position in positions], found
        candidates: list[int] = []
        distances: list[float] = []
        offset = 0
        for chunk in chunks:
            end = offset + len(chunk)
            local = wanted[(wanted >= offset) & (wanted < end)] - offset
            if len(local):
                positions, found = l2.nearest_subset(chunk, local, query, limit)
                for position, distance in zip(positions, found):
                    candidates.append(offset + int(local[position]))
                    distances.append(float(distance))
            offset = end
        if not candidates:
            return [], []
        order = sorted(
            range(len(candidates)),
            key=lambda index: (distances[index], candidates[index]),
        )
        keep = order[:limit]
        return [candidates[index] for index in keep], [distances[index] for index in keep]

    def set_vector_rows(self, rows) -> None:
        self._vector_rows = rows
        self._vector_chunks = []
        self._matrix = None

    def _gather(self, chunks, ids) -> np.ndarray:
        ids = np.asarray(ids, dtype=np.int64)
        if self._vector_rows is not None:
            return np.asarray(
                [self._vector_rows[int(index)] for index in ids], dtype=float
            )
        if len(chunks) == 1:
            return chunks[0][ids]
        offsets = np.cumsum([0] + [len(chunk) for chunk in chunks])
        out = np.empty((len(ids), chunks[0].shape[1]), dtype=chunks[0].dtype)
        for position, chunk in enumerate(chunks):
            mask = (ids >= offsets[position]) & (ids < offsets[position + 1])
            if mask.any():
                out[mask] = chunk[ids[mask] - offsets[position]]
        return out

    def _matrix_array(self) -> np.ndarray:
        if self._vector_rows is not None:
            return np.asarray(self._vector_rows, dtype=float)
        if self._matrix is None:
            self._matrix = (
                self._vector_chunks[0]
                if len(self._vector_chunks) == 1
                else np.concatenate(self._vector_chunks, axis=0)
            )
            self._vector_chunks = [self._matrix]
        return self._matrix

    def _decoded_array(self) -> np.ndarray:
        self._ensure_decoded_chunks()
        if self._decoded_matrix is None:
            self._decoded_matrix = (
                self._decoded_chunks[0]
                if len(self._decoded_chunks) == 1
                else np.concatenate(self._decoded_chunks, axis=0)
            )
            self._decoded_chunks = [self._decoded_matrix]
        return self._decoded_matrix

    @staticmethod
    def _check_search_args(k, probes, limit) -> None:
        if isinstance(k, bool) or not isinstance(k, int) or k < 0:
            raise ValueError("k must be a non-negative integer")
        for name, value in (("nprobe", probes), ("candidates", limit)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")

    def search(self, query, k: int = 1, nprobe: int | None = None, candidates: int | None = None):
        if self.centroids is None:
            raise RuntimeError("fit or add vectors before searching")
        probes = self.nprobe if nprobe is None else nprobe
        limit = self.candidates if candidates is None else candidates
        self._check_search_args(k, probes, limit)
        started = time.perf_counter()
        query_array = np.asarray(query, dtype=float)

        centroid_distances = np.sum(
            (self.centroids - query_array) ** 2, axis=1
        )
        cells = self._route_cells(centroid_distances, probes, nprobe)
        self._ensure_decoded_order()
        self._ensure_q8()
        ranges = self._cell_positions(cells)
        self.last_scanned = sum(end - start for start, end in ranges)
        if self.last_scanned == 0:
            self.last_candidate_count = 0
            self.last_timing = {"total_ms": (time.perf_counter() - started) * 1000}
            return [], []

        scan_started = time.perf_counter()
        positions, _ = self._scan_sorted(
            self._decoded_chunks[0] if self._decoded_chunks else None,
            ranges,
            query_array,
            limit,
            self._decoded_q8,
            self._decoded_scale,
        )
        assert self._decoded_order is not None
        candidate_ids = self._decoded_order[positions]
        return self._finish_search(query_array, candidate_ids, k, started, scan_started)

    def _finish_search(
        self, query_array, candidate_ids, k: int, started: float, scan_started: float
    ):
        scan_ms = (time.perf_counter() - scan_started) * 1000
        self.last_candidate_count = len(candidate_ids)
        rerank_started = time.perf_counter()
        vectors = self._gather(self._vector_chunks, candidate_ids)
        found, distances = l2.nearest(vectors, query_array, k)
        rerank_ms = (time.perf_counter() - rerank_started) * 1000
        self.last_timing = {
            "scan_ms": round(scan_ms, 3),
            "rerank_ms": round(rerank_ms, 3),
            "total_ms": round((time.perf_counter() - started) * 1000, 3),
        }
        return [int(candidate_ids[int(i)]) for i in found], distances

    def search_batch(self, queries, k: int = 1, nprobe=None, candidates=None):
        """Search a batch with batched centroid routing and shared scan caches.

        Queries that choose the same cell ranges in the exact subset range use
        one batched L2 scan; other queries keep the single-query scan. Hit
        order, distances, adaptive probes, and reranking stay identical to
        calling :meth:`search` for each query.
        """
        query_list = list(queries)
        if not query_list:
            return []
        if self.centroids is None:
            raise RuntimeError("fit or add vectors before searching")
        probes = self.nprobe if nprobe is None else nprobe
        limit = self.candidates if candidates is None else candidates
        self._check_search_args(k, probes, limit)
        query_arrays = [np.asarray(query, dtype=float) for query in query_list]
        self._ensure_decoded_order()
        self._ensure_q8()

        cells_per_query: list[np.ndarray] = []
        # Chunk the 3D centroid broadcast to keep batch memory bounded while
        # computing the same squared distances as the single-query path.
        chunk = max(
            1, (8 * 1024 * 1024) // max(1, self.nlist * self.dim * 8)
        )
        for start in range(0, len(query_arrays), chunk):
            block = np.asarray(query_arrays[start : start + chunk])
            distances = np.sum(
                (self.centroids[None, :, :] - block[:, None, :]) ** 2, axis=2
            )
            for centroid_distances in distances:
                cells_per_query.append(
                    self._route_cells(centroid_distances, probes, nprobe)
                )

        ranges_per_query = [self._cell_positions(cells) for cells in cells_per_query]
        results: list[tuple[list[int], list[float]] | None] = [None] * len(query_arrays)
        ids_cache: dict[tuple[tuple[int, int], ...], np.ndarray] = {}
        last_candidate_counts = [0] * len(query_arrays)
        last_timings: list[dict[str, float] | None] = [None] * len(query_arrays)

        # Group exact-subset scans that share cell ranges and fit the subset
        # path; one BLAS query block replaces one matrix product per query.
        groups: dict[tuple[tuple[int, int], ...], list[int]] = {}
        for index, ranges in enumerate(ranges_per_query):
            total = sum(end - start for start, end in ranges)
            if (
                0 < total < RANGE_SCAN_MIN_ROWS
                and self._decoded_q8 is None
            ):
                groups.setdefault(tuple(ranges), []).append(index)
        scanned = [sum(end - start for start, end in ranges) for ranges in ranges_per_query]
        grouped_results: dict[int, tuple[list[int], list[float]]] = {}
        for ranges_key, indices in groups.items():
            if len(indices) < 2:
                continue
            ranges = list(ranges_key)
            ids = self._range_id_array(ranges, ids_cache)
            matrix = self._decoded_chunks[0]
            values = matrix[ids]
            norms = self._ensure_decoded_norms()[ids]
            batch_queries = [query_arrays[index] for index in indices]
            batch_started = time.perf_counter()
            matches = l2.nearest_batch_arrays(
                values, batch_queries, limit, norms=norms
            )
            batch_finished = time.perf_counter()
            elapsed_ms = (batch_finished - batch_started) * 1000
            assert self._decoded_order is not None
            for index, (positions, _) in zip(indices, matches):
                candidate_ids = self._decoded_order[ids[positions]]
                self.last_scanned = scanned[index]
                found, distances = self._finish_search(
                    query_arrays[index],
                    candidate_ids,
                    k,
                    batch_started,
                    batch_finished - elapsed_ms / 1000,
                )
                last_candidate_counts[index] = self.last_candidate_count
                last_timings[index] = self.last_timing
                grouped_results[index] = (found, distances)
                results[index] = (found, distances)

        for index, query_array in enumerate(query_arrays):
            if index in grouped_results:
                continue
            query_started = time.perf_counter()
            ranges = ranges_per_query[index]
            self.last_scanned = scanned[index]
            if scanned[index] == 0:
                last_candidate_counts[index] = 0
                last_timings[index] = {
                    "total_ms": (time.perf_counter() - query_started) * 1000
                }
                results[index] = ([], [])
                continue
            scan_started = time.perf_counter()
            positions, _ = self._scan_sorted(
                self._decoded_chunks[0] if self._decoded_chunks else None,
                ranges,
                query_array,
                limit,
                self._decoded_q8,
                self._decoded_scale,
                ids_cache,
            )
            assert self._decoded_order is not None
            candidate_ids = self._decoded_order[positions]
            results[index] = self._finish_search(
                query_array,
                candidate_ids,
                k,
                query_started,
                scan_started,
            )
            last_candidate_counts[index] = self.last_candidate_count
            last_timings[index] = self.last_timing
        self.last_scanned = scanned[-1]
        self.last_candidate_count = last_candidate_counts[-1]
        self.last_timing = last_timings[-1] or {"total_ms": 0.0}
        return results

    def payload(self, index: int):
        return self._payloads[index]

    def code_rows(self):
        for chunk in self._code_chunks:
            for row in chunk:
                if row.ndim == 2:
                    yield tuple(tuple(int(value) for value in block) for block in row)
                else:
                    yield tuple(int(value) for value in row)

    def state_dict(self) -> dict | None:
        if self.centroids is None or not self._length:
            return None
        codes = (
            self._code_chunks[0]
            if len(self._code_chunks) == 1
            else np.concatenate(self._code_chunks, axis=0)
        )
        self._ensure_list_csr()
        state = {
            "type": self._kind,
            "nlist": self.nlist,
            "nprobe": self.nprobe,
            "candidates": self.candidates,
            "adaptive_nprobe": self.adaptive_nprobe,
            "adaptive_extra": self.adaptive_extra,
            "affine": self.pq.affine,
            "cell_scale": self.pq.cell_scale,
            "centroids": self.centroids,
            "codes": codes,
            "labels": np.asarray(self._labels, dtype=np.int32),
            "list_offsets": self._list_offsets,
            "list_ids": self._list_ids,
        }
        if self.pq.center is not None:
            state["center"] = self.pq.center
            state["scale"] = self.pq.scale
        if (
            getattr(self, "persist_q8", True)
            and self._decoded_q8 is not None
            and self._decoded_scale is not None
        ):
            state["q8"] = self._decoded_q8
            state["q8_scale"] = self._decoded_scale
        return state

    def load_state(self, meta, arrays, vectors, payloads) -> "D4IVFPQIndex":
        self.nlist = meta["nlist"]
        self.nprobe = meta["nprobe"]
        self.candidates = meta["candidates"]
        self.adaptive_nprobe = meta.get("adaptive_nprobe")
        self.adaptive_extra = int(meta.get("adaptive_extra", 2))
        self.pq.affine = meta["affine"]
        self.pq.cell_scale = meta["cell_scale"]
        if self.pq.affine:
            self.pq.center = np.asarray(arrays["center"], dtype=float)
            self.pq.scale = np.asarray(arrays["scale"], dtype=float)
        self.centroids = np.asarray(arrays["centroids"], dtype=float)
        codes = np.asarray(arrays["codes"])
        if codes.dtype.kind == "i" and codes.dtype.itemsize <= 8:
            self.code_dtype = codes.dtype
        elif codes.dtype != self.code_dtype:
            codes = codes.astype(self.code_dtype)
        self._code_chunks = [codes]
        self._labels = arrays["labels"].tolist()
        vector_chunk = np.asarray(vectors)
        if vector_chunk.dtype.kind != "f":
            vector_chunk = vector_chunk.astype(np.float64)
        self._vector_chunks = [vector_chunk]
        self._vector_rows = None
        self._length = len(vector_chunk)
        self._payloads = list(payloads)
        self._list_arrays = [None] * self.nlist
        self._list_offsets = None
        self._list_ids = None
        self._decoded_order = None
        self._decoded_norms = None
        self._decoded_q8 = None
        self._decoded_scale = None
        self._decoded_released = False
        self._decoded_chunks = []
        self._matrix = None
        self._decoded_matrix = None
        if "list_offsets" in arrays and "list_ids" in arrays:
            try:
                self._list_offsets, self._list_ids = self._validate_list_csr(
                    arrays["list_offsets"], arrays["list_ids"], self.nlist, self._length
                )
            except (TypeError, ValueError):
                # The CSR is an acceleration hint, not the source of truth.
                # Rebuild it from labels when a legacy or damaged state is seen.
                self._list_offsets = None
                self._list_ids = None
        q8 = arrays.get("q8")
        q8_scale = arrays.get("q8_scale")
        if self._list_ids is not None and q8 is not None and q8_scale is not None:
            q8_array = np.asarray(q8)
            scale_array = np.asarray(q8_scale, dtype=np.float32)
            if (
                q8_array.dtype == np.int8
                and q8_array.shape == (self._length, self.dim)
                and scale_array.shape == (self.dim,)
            ):
                self._decoded_order = self._list_ids
                self._decoded_q8 = q8_array
                self._decoded_scale = scale_array
                self._decoded_released = True
                return self
        labels_array = np.asarray(self._labels, dtype=np.int64)
        decoded_chunk = (
            self.centroids[labels_array].astype(np.float32)
            + self.pq.decode_batch(codes)
        )
        if self._list_ids is not None:
            decoded_chunk = decoded_chunk[self._list_ids]
            self._decoded_order = self._list_ids
        self._decoded_chunks = [decoded_chunk]
        self._decoded_matrix = decoded_chunk
        return self
