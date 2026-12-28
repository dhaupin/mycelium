"""A small persistent key-value store with nearest-neighbor lookup.

Keys are strings. Each entry holds a vector and an optional JSON-serializable
payload. The store keeps vectors for reranking when available; compact
snapshots store packed codes and decode them on load. It builds the configured
search index on demand. Deletes and updates mark the index stale; the next
search rebuilds it.

Snapshots are a single compressed ``.npz`` file containing a JSON manifest
(keys, payloads, index configuration) plus either exact vectors or packed
compact codes, and optional index and payload-index state.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import warnings
import zipfile
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from ..fsutil import fsync_directory
from . import l2
from .d4_index import D4Index, D4PQIndex
from .e8_index import E8IVFPQIndex, E8PQIndex
from .graph import GraphIndex
from .ivf import D4IVFPQIndex
from .lane_scope import normalize_visibility
from .codecs import make_codec
from .receipt import (
    FitSaturationError,
    FitSaturationWarning,
    fit_digest,
    reconstruction,
    saturation,
)
from .wal import WalAppendState, append_records, code_bytes, read_records
from ..jsonutil import clone_payload, validate_payload
from .columns import PayloadColumns
from ..payload_index import (
    EXTREME_UNKNOWN,
    PayloadIndex,
    _compound_constraints,
    _posting,
    _range_slice,
    candidate_count,
    candidate_keys,
    canonical,
    ordered_extreme,
    exact_candidate_count,
    exact_candidate_count_in_range,
    estimate_candidate_count,
    exact_candidate_ids,
    exact_candidate_keys,
    is_plannable,
)


def _compound_payload_count(store, where, index, low, high):
    """Count a compound exact filter from postings and stored payloads.

    Equality fields use their existing posting sets. The single range field is
    read from the stored payload for each key of the smallest equality posting,
    or from the narrow ordered slice when that slice is smaller than the
    posting. No new key string set is built. ``None`` keeps the existing
    exact-count fallback for shapes outside this fast path.
    """
    constraints = _compound_constraints(where)
    if constraints is None:
        return None
    equalities, ranges = constraints
    if not equalities or len(ranges) > 1:
        return None
    equality_fields = {field for field, _operand in equalities}
    if equality_fields & set(ranges) or len(equality_fields | set(ranges)) < 2:
        return None
    if low is not None and not isinstance(low, str):
        return None
    if high is not None and not isinstance(high, str):
        return None
    postings = []
    seen = {}
    for field, operand in equalities:
        encoded = canonical(operand)
        previous = seen.get(field)
        if previous is not None:
            if previous != encoded:
                return 0
            continue
        seen[field] = encoded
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
        if len(postings) == 1 and low is None and high is None:
            return len(smallest)
        total = 0
        for key in smallest:
            if low is not None and key < low:
                continue
            if high is not None and key >= high:
                continue
            if others and not all(key in posting for posting in others):
                continue
            total += 1
        return total
    field, bounds = next(iter(ranges.items()))
    slice_info = _range_slice(index, field, bounds)
    if slice_info is None:
        return None
    entries, start, end = slice_info
    if end <= start:
        return 0
    slice_len = end - start
    single = len(postings) == 1
    range_exists = index._exists.get(field)
    all_keys_ordered = (
        range_exists is not None
        and len(entries) == len(index._keys)
        and len(range_exists) == len(index._keys)
    )
    complement_len = len(entries) - slice_len
    use_payload = False
    if low is None and high is None:
        if (
            all_keys_ordered
            and complement_len
            and complement_len + len(smallest) < slice_len
        ):
            # Every key is present and ordered on the range field, so counting
            # the narrow outside slices and subtracting is exact and cheap.
            if single:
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
        if slice_len > len(smallest) * 25:
            use_payload = True
    elif slice_len > len(smallest):
        # With key bounds, testing the posting keys first skips most payload
        # reads and is cheaper than walking the whole ordered value slice.
        use_payload = True
    if not use_payload:
        total = 0
        if single:
            target = smallest
            if low is None and high is None:
                for _value, key in entries[start:end]:
                    if key in target:
                        total += 1
            elif high is None:
                for _value, key in entries[start:end]:
                    if key >= low and key in target:
                        total += 1
            elif low is None:
                for _value, key in entries[start:end]:
                    if key < high and key in target:
                        total += 1
            else:
                for _value, key in entries[start:end]:
                    if low <= key < high and key in target:
                        total += 1
            return total
        for _value, key in entries[start:end]:
            if low is not None and key < low:
                continue
            if high is not None and key >= high:
                continue
            if key in smallest and all(key in posting for posting in others):
                total += 1
        return total
    number_kind = not isinstance(bounds[0][1], str)
    bound_list = tuple(bounds)
    key_to_id = store._key_to_id
    payloads = store._payloads
    total = 0
    for key in smallest:
        if low is not None and key < low:
            continue
        if high is not None and key >= high:
            continue
        if others and not all(key in posting for posting in others):
            continue
        value = payloads[key_to_id[key]].get(field)
        if number_kind:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            if isinstance(value, float) and math.isnan(value):
                continue
        elif not isinstance(value, str):
            continue
        matched = True
        for operator, operand in bound_list:
            if operator == "$gte":
                if value < operand:
                    matched = False
                    break
            elif operator == "$gt":
                if value <= operand:
                    matched = False
                    break
            elif operator == "$lte":
                if value > operand:
                    matched = False
                    break
            elif value >= operand:
                matched = False
                break
        if matched:
            total += 1
    return total

# New stores stay exact while the collection is small. Above this count the
# automatic profile selects a compressed index that can still answer at 1M.
AUTO_INDEX_THRESHOLD = 50_000
AUTO_NLIST_MAX = 256
AUTO_VECTORS_PER_LIST = 4096
AUTO_SCAN_FRACTION = 3 / 32
_PAYLOAD_INDEX_BULK_DELETE_DIVISOR = 32
# A batch at or below 1/16 of the store shifts columns in place; a wider batch
# compacts. Above the crossover the per-key memmove outweighs one rebuild.
_SPARSE_DELETE_DIVISOR = 16
# A point delete marks its row dead instead of shifting the row map on every
# statement. Dense reads, snapshots, and index builds compact in original row
# order; a large dead fraction triggers the same ordered compaction.
_TOMBSTONE_MIN = 1024
_TOMBSTONE_DIVISOR = 4

SNAPSHOT_VERSION = 1
INDEX_KWARG_NAMES = frozenset(
    {
        "probes",
        "candidates",
        "affine",
        "cell_scale",
        "nlist",
        "nprobe",
        "seed",
        "train_sample",
        "adaptive_nprobe",
        "adaptive_extra",
        "m",
        "ef_construction",
        "ef_search",
    }
)


def _reject_constant(value: str):
    raise ValueError(f"snapshot metadata has a non-finite number: {value}")


def _payload_digest(keys, payloads) -> str:
    encoded = json.dumps(
        {"keys": list(keys), "payloads": list(payloads)},
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _all_finite(array: np.ndarray) -> bool:
    """True when every element is finite.

    Two numpy dispatches cost more than the work for a short vector, which is
    the common case for a row write, so small arrays are checked in Python.
    """
    if array.size <= 32:
        return all(map(math.isfinite, array.tolist()))
    return bool(np.isfinite(array).all())


@contextmanager
def _open_snapshot(source: Path):
    """Open a snapshot, turning archive failures into a ValueError.

    NumPy reports a truncated archive as EOFError, BadZipFile, or a bare
    ValueError from its pickle probe; callers should see one error type with
    the path attached. Validation errors raised by the body pass through.
    """
    try:
        archive = np.load(source, allow_pickle=False)
    except Exception as error:
        raise ValueError(f"cannot read snapshot {source}: {error}") from error
    try:
        with archive as data:
            yield data
    except ValueError as error:
        if isinstance(error, json.JSONDecodeError):
            raise ValueError(f"cannot read snapshot {source}: {error}") from error
        raise
    except Exception as error:
        raise ValueError(f"cannot read snapshot {source}: {error}") from error


class Match(NamedTuple):
    key: str
    distance: float
    payload: Any


class _LazyDecodedVectors:
    """Decode compact snapshot codes to vectors one row or chunk at a time."""

    _CHUNK = 8192

    def __init__(self, codes, codec, dtype=None):
        self._codes = codes
        self._codec = codec
        self._dtype = np.dtype(dtype) if dtype is not None else None
        self._count = len(codes)

    @property
    def dtype(self):
        if self._dtype is not None:
            return self._dtype
        return np.dtype(np.float64)

    def __len__(self) -> int:
        return self._count

    def __bool__(self) -> bool:
        return self._count > 0

    def _cast(self, rows: np.ndarray) -> np.ndarray:
        if self._dtype is not None and rows.dtype != self._dtype:
            return rows.astype(self._dtype, copy=False)
        return rows

    def _row(self, index: int) -> np.ndarray:
        code = self._codes[index]
        if code is None:
            raise ValueError(f"missing compact code for record {index}")
        row = self._codec.decode(code)
        if self._dtype is not None:
            row = np.asarray(row, dtype=self._dtype)
        else:
            row = np.asarray(row, dtype=float)
        return row

    def _rows(self, start: int, stop: int) -> np.ndarray:
        codes = self._codes[start:stop]
        for offset, code in enumerate(codes):
            if code is None:
                raise ValueError(
                    f"missing compact code for record {start + offset}"
                )
        rows = np.asarray(self._codec.decode_batch(codes), dtype=float)
        return self._cast(rows)

    def rows_at(self, indices) -> np.ndarray:
        """Decode selected row indices in bounded chunks, preserving order."""
        positions = [int(index) for index in indices]
        if not positions:
            dim = getattr(self._codec, "dim", 0)
            return np.empty((0, dim), dtype=self.dtype)
        normalized = []
        for position in positions:
            if position < 0:
                position += self._count
            if position < 0 or position >= self._count:
                raise IndexError("vector index out of range")
            normalized.append(position)
        chunks = []
        for start in range(0, len(normalized), self._CHUNK):
            chunk = normalized[start : start + self._CHUNK]
            codes = []
            for position in chunk:
                code = self._codes[position]
                if code is None:
                    raise ValueError(
                        f"missing compact code for record {position}"
                    )
                codes.append(code)
            rows = np.asarray(self._codec.decode_batch(codes), dtype=float)
            chunks.append(self._cast(rows))
        if len(chunks) == 1:
            return np.ascontiguousarray(chunks[0])
        return np.ascontiguousarray(np.concatenate(chunks, axis=0))

    def __getitem__(self, index):
        if isinstance(index, slice):
            positions = range(*index.indices(self._count))
            if index.step in (None, 1) and len(positions):
                rows = self._rows(positions.start, positions.stop)
                return [rows[offset] for offset in range(len(rows))]
            return [self._row(position) for position in positions]
        if isinstance(index, bool) or not isinstance(
            index, (int, np.integer)
        ):
            raise TypeError("vector index must be an integer")
        index = int(index)
        if index < 0:
            index += self._count
        if index < 0 or index >= self._count:
            raise IndexError("vector index out of range")
        return self._row(index)

    def __iter__(self):
        for start in range(0, self._count, self._CHUNK):
            rows = self._rows(start, min(start + self._CHUNK, self._count))
            for offset in range(len(rows)):
                yield rows[offset]

    def __array__(self, dtype=None, copy=None):
        rows = self.to_list()
        array = np.asarray(
            rows, dtype=dtype if dtype is not None else self.dtype
        )
        if copy:
            array = array.copy()
        return array

    def to_list(self) -> list[np.ndarray]:
        result: list[np.ndarray] = []
        for start in range(0, self._count, self._CHUNK):
            rows = self._rows(start, min(start + self._CHUNK, self._count))
            result.extend(rows[offset] for offset in range(len(rows)))
        return result


class FlatIndex:
    """Exact brute-force index. Always correct; used as the baseline."""

    def __init__(self, dim: int):
        self.dim = dim
        self._kind = "flat"
        self._vectors: list[np.ndarray] = []
        self._payloads: list = []
        self._matrix: np.ndarray | None = None
        self._norms: np.ndarray | None = None

    def __len__(self) -> int:
        return len(self._vectors)

    def add(self, vectors, payloads=None) -> "FlatIndex":
        array = np.asarray(vectors)
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"FlatIndex expects an (N, {self.dim}) array")
        if array.dtype.kind != "f":
            array = array.astype(np.float64)
        elif array.dtype not in (np.float32, np.float64):
            array = array.astype(np.float32)
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        self._vectors.extend(array)
        self._payloads.extend(payloads)
        self._matrix = None
        self._norms = None
        return self

    def search(self, query, k: int = 1):
        if not self._vectors:
            return [], []
        if self._matrix is None:
            self._matrix = np.asarray(self._vectors)
            self._norms = None
        if self._norms is None:
            self._norms = np.einsum(
                "ij,ij->i", self._matrix, self._matrix
            ).astype(self._matrix.dtype, copy=False)
        return l2.nearest(self._matrix, query, k, norms=self._norms)

    def search_batch(self, queries, k: int = 1):
        queries = list(queries)
        if not self._vectors:
            return [([], []) for _ in queries]
        if not queries:
            return []
        if self._matrix is None:
            self._matrix = np.asarray(self._vectors)
            self._norms = None
        if self._norms is None:
            self._norms = np.einsum(
                "ij,ij->i", self._matrix, self._matrix
            ).astype(self._matrix.dtype, copy=False)
        return l2.nearest_batch(self._matrix, queries, k, norms=self._norms)

    def payload(self, index: int):
        return self._payloads[index]

    def state_dict(self) -> dict | None:
        return {"type": self._kind} if self._vectors else None

    def load_state(self, meta, arrays, vectors, payloads) -> "FlatIndex":
        self.add(np.asarray(vectors), list(payloads))
        return self


class MyceliumKV:
    """Persistent key-value store with vector search.

    ``index`` is one of ``auto``, ``flat``, ``d4``, ``d4pq``, ``e8pq``,
    ``ivf``, ``e8ivf``, or ``graph``. ``graph`` is an optional HNSW accelerator
    that needs the ``mycelium-db[graph]`` extra. ``auto`` stays exact below
    50,000 vectors, then picks ``e8ivf`` for 8-aligned dimensions or ``ivf``
    for 4-aligned dimensions. Extra keyword arguments go to the index
    constructor.
    """

    #: ``put_many`` accepts ``changed=``: the field names the caller assigned,
    #: so the payload index can skip the per-row diff of untouched fields.
    accepts_changed_fields = True

    def __init__(
        self,
        dim: int,
        index: str = "auto",
        path=None,
        metric: str = "l2",
        auto_flush: bool = True,
        log: bool = True,
        fsync: bool = True,
        log_path=None,
        compact: bool = False,
        compact_codec: str | None = None,
        compact_bits: int = 6,
        residual_bits: int = 5,
        lane_visibility: str = "public",
        wal_limit_bytes: int | None = None,
        space: str | None = None,
        fit_policy: str = "warn",
        fit_saturation_threshold: float = 0.01,
        persist_index: bool = True,
        persist_q8: bool = True,
        snapshot_compresslevel: int = 6,
        **index_kwargs,
    ):
        if dim <= 0:
            raise ValueError("dim must be positive")
        if metric != "l2":
            raise ValueError("only squared L2 distance is supported")
        if space is not None and (not isinstance(space, str) or not space):
            raise ValueError("space must be a non-empty string or None")
        policy = str(fit_policy).lower()
        if policy not in {"ignore", "warn", "refit", "error"}:
            raise ValueError(
                "fit_policy must be ignore, warn, refit, or error"
            )
        try:
            threshold = float(fit_saturation_threshold)
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError(
                "fit_saturation_threshold must be between 0 and 1"
            ) from error
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("fit_saturation_threshold must be between 0 and 1")
        self.fit_policy = policy
        self.fit_saturation_threshold = threshold
        self.persist_index = bool(persist_index)
        self.persist_q8 = bool(persist_q8)
        if not isinstance(snapshot_compresslevel, int) or isinstance(
            snapshot_compresslevel, bool
        ):
            raise ValueError("snapshot_compresslevel must be an integer")
        if not 0 <= snapshot_compresslevel <= 9:
            raise ValueError("snapshot_compresslevel must be between 0 and 9")
        self.snapshot_compresslevel = snapshot_compresslevel
        self.fit_generation = 0
        self.fit_sha256: str | None = None
        self.fit_basis: str | None = None
        self.fit_saturation: dict | None = None
        self.fit_reconstruction: dict | None = None
        self._fit_warned_generation: int | None = None
        self.dim = dim
        # An opaque name for the vector space (model + corpus), never parsed by
        # the store. It travels in the snapshot so two spaces cannot be merged
        # by accident.
        self.space = space
        if compact and compact_codec is None:
            compact_codec = (
                "packed-d4"
                if dim % 4 == 0 and dim % 8 != 0
                else "packed-residual-e8"
            )
        if compact:
            try:
                make_codec(compact_codec, dim, compact_bits, residual_bits)
            except ValueError as error:
                if (
                    compact_codec != "packed-residual-e8"
                    or dim % 8 == 0
                    or "multiple of 8" not in str(error)
                ):
                    raise
                hint = "packed-d4" if dim % 4 == 0 else "scalar-int8"
                raise ValueError(
                    f"dim {dim} is not a multiple of 8 for packed-residual-e8; "
                    f"pass compact_codec={hint!r}"
                ) from error
        self.index_mode = index
        self.index_name = index
        self.vector_dtype: np.dtype | None = None
        self.vectors_loaded = True
        self.metric = metric
        self.compact = compact
        self.compact_codec = compact_codec or "packed-residual-e8"
        self.compact_bits = compact_bits
        self.residual_bits = residual_bits
        # Optional first-compact lane-selection record. It is written into
        # snapshot compact metadata only when present, so old snapshots and
        # opt-out collections keep the exact existing manifest shape.
        self.lane_selection: dict | None = None
        self.lane_visibility = normalize_visibility(lane_visibility)
        self.wal_limit_bytes = wal_limit_bytes
        self.index_kwargs = dict(index_kwargs)
        self.path = Path(path) if path is not None else None
        self.auto_flush = auto_flush
        # A compact flush re-encodes every vector, so auto-flush would be
        # quadratic in the number of puts.
        if compact and auto_flush and self.path is not None:
            self.auto_flush = False
        self.log_enabled = log
        self.fsync = fsync
        self._log_path_explicit = log_path is not None
        if not log:
            self.log_path = None
        elif log_path is not None:
            self.log_path = Path(log_path)
        elif self.path is not None:
            self.log_path = self.path.parent / (self.path.name + ".wal")
        else:
            self.log_path = None
        self._wal_state = WalAppendState()
        self._keys: list[str] = []
        self._key_to_id: dict[str, int] = {}
        self._vectors: list[np.ndarray] = []
        self._vector_basis: list[str] = []
        self._payloads: list = []
        self._tombstones: set[int] = set()
        self._unsaved = False
        self._codec: object | None = None
        self._codes: list[bytes | None] | None = [] if compact else None
        if self.index_name == "auto":
            self.index_name = self._resolved_index_name()
        self._index = self._make_index()
        self._index.persist_q8 = self.persist_q8
        if isinstance(self._index, FlatIndex):
            # The flat index shares the store's row objects. Exact flat search
            # reads the contiguous cache below, so no second matrix is built.
            self._index._vectors = self._vectors
            self._index._payloads = self._payloads
        # A fresh non-flat index has no fit yet; the first search or warm
        # builds it from the full corpus. A loaded snapshot clears this flag
        # after its persisted index state is restored.
        self._dirty = not isinstance(self._index, FlatIndex)
        self._payload_index: PayloadIndex | None = None
        self._payload_columns: PayloadColumns | None = None
        self.wal_repair: dict | None = None
        self._revision = 0
        self._exact_count_cache = None
        self._ordered_keys_cache: list[str] | None = None
        self._bounds_cache: tuple[str | None, str | None] | None = None
        self._separator_cache: dict[str, bool] = {}
        self._matrix_cache: np.ndarray | None = None
        self._matrix_norms: np.ndarray | None = None
        self._matrix_rows = 0
        self._code_matrix_cache: np.ndarray | None = None
        self._code_matrix_norms: np.ndarray | None = None

    def _resolved_index_name(self) -> str:
        if self.index_mode != "auto":
            return self.index_mode
        if len(self._vectors) < AUTO_INDEX_THRESHOLD:
            return "flat"
        if self.dim % 8 == 0:
            return "e8ivf"
        if self.dim % 4 == 0:
            return "ivf"
        return "flat"

    def _auto_index_kwargs(self) -> dict:
        kwargs = dict(self.index_kwargs)
        if self.index_mode != "auto":
            return kwargs
        if "nlist" not in kwargs:
            count = len(self._vectors)
            kwargs["nlist"] = max(
                1, min(AUTO_NLIST_MAX, count // AUTO_VECTORS_PER_LIST)
            )
        if "nprobe" not in kwargs:
            kwargs["nprobe"] = max(4, round(kwargs["nlist"] * AUTO_SCAN_FRACTION))
        return kwargs

    def _make_index(self):
        if self.index_name == "flat":
            return FlatIndex(self.dim)
        if self.index_name == "d4":
            if self.dim != 4:
                raise ValueError("the d4 index requires dim=4")
            return D4Index(**self.index_kwargs)
        if self.index_name == "d4pq":
            return D4PQIndex(self.dim, **self.index_kwargs)
        if self.index_name == "e8pq":
            return E8PQIndex(self.dim, **self.index_kwargs)
        if self.index_name == "ivf":
            kwargs = self._auto_index_kwargs()
            return D4IVFPQIndex(self.dim, **kwargs)
        if self.index_name == "e8ivf":
            kwargs = self._auto_index_kwargs()
            return E8IVFPQIndex(self.dim, **kwargs)
        if self.index_name == "graph":
            return GraphIndex(self.dim, **self.index_kwargs)
        raise ValueError(
            "index must be one of auto, flat, d4, d4pq, e8pq, ivf, e8ivf, graph"
        )

    def _vector(
        self, vector, *, learn_dtype: bool = True, copy: bool = False
    ) -> np.ndarray:
        array = np.asarray(vector)
        if array.dtype.kind != "f":
            array = array.astype(np.float64)
        elif array.dtype not in (np.float32, np.float64):
            array = array.astype(np.float32)
        array = array.reshape(-1)
        if array.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        if not _all_finite(array):
            raise ValueError("vector must contain finite values")
        if learn_dtype:
            if self.vector_dtype is None:
                self.vector_dtype = array.dtype
            elif array.dtype != self.vector_dtype:
                array = array.astype(self.vector_dtype)
        elif self.vector_dtype is not None and array.dtype != self.vector_dtype:
            array = array.astype(self.vector_dtype)
        return array.copy() if copy else array

    def mark_dirty(self) -> None:
        """Mark in-memory state as changed since the last snapshot."""
        self._unsaved = True

    def is_dirty(self) -> bool:
        """Return True when the next flush must write a snapshot."""
        return self._unsaved or self.has_pending_wal()

    def _mark_saved(self) -> None:
        self._unsaved = False

    def _materialize_vectors(self):
        vectors = self._vectors
        if isinstance(vectors, _LazyDecodedVectors):
            self._vectors = vectors.to_list()
            self._matrix_cache = None
            self._matrix_norms = None
            self._matrix_rows = 0
            if isinstance(self._index, FlatIndex):
                self._index._vectors = self._vectors
            return self._vectors
        return vectors

    def _require_vectors(self, action: str) -> None:
        if not self.vectors_loaded:
            raise ValueError(
                f"cannot {action} a store loaded with load_vectors=False; "
                "reopen with load_vectors=True"
            )
        if isinstance(self._vectors, _LazyDecodedVectors):
            self._materialize_vectors()

    def has_pending_wal(self) -> bool:
        return bool(
            self.log_path is not None
            and self.log_path.exists()
            and self.log_path.stat().st_size > 0
        )

    def _invalidate_vector_cache(self) -> None:
        self._matrix_cache = None
        self._matrix_norms = None
        self._matrix_rows = 0
        if isinstance(self._index, FlatIndex):
            self._index._matrix = None
            self._index._norms = None

    def _invalidate_code_cache(self) -> None:
        self._code_matrix_cache = None
        self._code_matrix_norms = None

    def _matrix_dtype(self) -> np.dtype:
        if self.vector_dtype is not None:
            return np.dtype(self.vector_dtype)
        if self._vectors:
            dtype = self._vectors[0].dtype
            if dtype.kind == "f" and dtype in (np.float32, np.float64):
                return dtype
        return np.dtype(np.float64)

    def _reserve_matrix(self, needed: int) -> None:
        cache = self._matrix_cache
        if cache is None:
            return
        capacity = int(cache.shape[0])
        if needed <= capacity:
            return
        new_capacity = max(needed, capacity + max(64, capacity // 8))
        grown = np.empty((new_capacity, self.dim), dtype=cache.dtype)
        rows = min(self._matrix_rows, capacity)
        if rows:
            grown[:rows] = cache[:rows]
        norms = None
        if self._matrix_norms is not None:
            norms = np.empty(new_capacity, dtype=self._matrix_norms.dtype)
            if rows:
                norms[:rows] = self._matrix_norms[:rows]
        self._matrix_cache = grown
        self._matrix_norms = norms

    def _update_vector_cache_row(self, index: int, array: np.ndarray) -> None:
        cache = self._matrix_cache
        if cache is None:
            return
        if self._matrix_rows != len(self._vectors):
            self._invalidate_vector_cache()
            return
        row = np.asarray(array, dtype=cache.dtype)
        cache[index] = row
        if self._matrix_norms is not None:
            self._matrix_norms[index] = np.einsum("i,i->", row, row)
        if isinstance(self._index, FlatIndex):
            self._index._matrix = None
            self._index._norms = None

    def _append_vector_cache_row(self, array: np.ndarray) -> None:
        cache = self._matrix_cache
        if cache is None:
            return
        if self._matrix_rows != len(self._vectors) - 1:
            self._invalidate_vector_cache()
            return
        self._reserve_matrix(self._matrix_rows + 1)
        cache = self._matrix_cache
        assert cache is not None
        index = self._matrix_rows
        row = np.asarray(array, dtype=cache.dtype)
        cache[index] = row
        if self._matrix_norms is not None:
            self._matrix_norms[index] = np.einsum("i,i->", row, row)
        self._matrix_rows += 1
        if isinstance(self._index, FlatIndex):
            self._index._matrix = None
            self._index._norms = None

    def _vector_matrix(self) -> tuple[np.ndarray, np.ndarray]:
        """Return the owned contiguous vector matrix and cached squared norms."""
        self._compact_deleted()
        self._require_vectors("search vectors")
        count = len(self._vectors)
        dtype = self._matrix_dtype()
        if not count:
            empty = np.empty((0, self.dim), dtype=dtype)
            return empty, np.empty(0, dtype=dtype)
        cache = self._matrix_cache
        if (
            cache is None
            or self._matrix_rows != count
            or cache.shape[0] < count
            or cache.shape[1] != self.dim
            or cache.dtype != dtype
        ):
            if count == 1:
                cache = np.asarray(self._vectors[0], dtype=dtype).reshape(
                    1, self.dim
                )
            else:
                cache = np.asarray(self._vectors, dtype=dtype)
            if not cache.flags.c_contiguous:
                cache = np.ascontiguousarray(cache)
            self._matrix_cache = cache
            self._matrix_norms = None
            self._matrix_rows = count
        matrix = cache[:count]
        if self._matrix_norms is None or len(self._matrix_norms) < count:
            norms = np.empty(cache.shape[0], dtype=matrix.dtype)
            norms[:count] = np.einsum("ij,ij->i", matrix, matrix).astype(
                matrix.dtype, copy=False
            )
            self._matrix_norms = norms
        norms = self._matrix_norms[:count]
        if isinstance(self._index, FlatIndex):
            self._index._vectors = self._vectors
            self._index._payloads = self._payloads
            self._index._matrix = matrix
            self._index._norms = norms
        return matrix, norms

    def _lazy_subset_matrix(self, ids) -> tuple[np.ndarray, np.ndarray]:
        """Decode only selected lazy rows and return their matrix and norms."""
        vectors = self._vectors
        assert isinstance(vectors, _LazyDecodedVectors)
        matrix = vectors.rows_at(ids)
        dtype = (
            np.dtype(self.vector_dtype)
            if self.vector_dtype is not None
            else vectors.dtype
        )
        if matrix.dtype != dtype:
            matrix = matrix.astype(dtype, copy=False)
        if not matrix.flags.c_contiguous:
            matrix = np.ascontiguousarray(matrix)
        norms = np.einsum("ij,ij->i", matrix, matrix).astype(
            matrix.dtype, copy=False
        )
        return matrix, norms

    def _flat_fast_path(self) -> bool:
        self._compact_deleted()
        if self.index_name != "flat":
            return False
        if self.index_mode == "auto" and self._resolved_index_name() != "flat":
            self._ensure_index()
            return False
        if self._dirty:
            self._dirty = False
        if isinstance(self._index, FlatIndex):
            self._index._vectors = self._vectors
            self._index._payloads = self._payloads
        return True

    def _code_search_matrix(self) -> tuple[np.ndarray, np.ndarray]:
        """Return the decoded code matrix and cached norms for code search."""
        self._compact_deleted()
        codec = self._codec
        codes = self._codes or []
        if codec is None or not codes:
            raise ValueError("source='codes' needs a fitted codec; flush first")
        if len(codes) != len(self._keys) or any(code is None for code in codes):
            raise ValueError("source='codes' needs one code per record; flush first")
        if self._code_matrix_cache is None or len(self._code_matrix_cache) != len(codes):
            matrix = np.asarray(
                codec.decode_batch([bytes(code) for code in codes]), dtype=float
            )
            if not matrix.flags.c_contiguous:
                matrix = np.ascontiguousarray(matrix)
            self._code_matrix_cache = matrix
            self._code_matrix_norms = None
        matrix = self._code_matrix_cache
        if self._code_matrix_norms is None or len(self._code_matrix_norms) != len(matrix):
            self._code_matrix_norms = np.einsum("ij,ij->i", matrix, matrix).astype(
                matrix.dtype, copy=False
            )
        return matrix, self._code_matrix_norms

    def _ensure_index(self) -> None:
        self._compact_deleted()
        if not self._dirty:
            return
        self._require_vectors("build an index")
        if self.persist_index:
            self.mark_dirty()
        resolved = self._resolved_index_name()
        if resolved != self.index_name:
            self.index_name = resolved
        if self.index_name == "flat":
            if not isinstance(self._index, FlatIndex):
                self._index = FlatIndex(self.dim)
                self._index.persist_q8 = self.persist_q8
            self._index._vectors = self._vectors
            self._index._payloads = self._payloads
            self._index._matrix = None
            self._index._norms = None
            self._dirty = False
            return
        self._index = self._make_index()
        self._index.persist_q8 = self.persist_q8
        if self._vectors:
            count = len(self._vectors)
            fit = getattr(self._index, "fit", None)
            if fit is not None:
                step = max(1, count // 10_000)
                fit(np.asarray(self._vectors[::step]))
            batch_size = 100_000
            add_matrix = getattr(self._index, "add_matrix", None)
            for start in range(0, count, batch_size):
                end = min(start + batch_size, count)
                batch = np.asarray(self._vectors[start:end])
                keys = list(self._keys[start:end])
                if add_matrix is not None:
                    add_matrix(batch, keys, keep_vectors=False)
                else:
                    self._index.add(batch, keys)
            set_rows = getattr(self._index, "set_vector_rows", None)
            if set_rows is not None:
                set_rows(self._vectors)
        self._dirty = False

    def _maybe_flush(self) -> None:
        if self.auto_flush and self.path is not None:
            self.flush()
            return
        if (
            self.wal_limit_bytes is not None
            and self.path is not None
            and self.log_path is not None
            and self.log_path.exists()
            and self.log_path.stat().st_size >= self.wal_limit_bytes
        ):
            self.flush()

    def _fit_basis(self) -> str:
        self._compact_deleted()
        if not self._vectors:
            return "empty"
        bases = set(self._vector_basis)
        if bases == {"original"}:
            return "original"
        if bases == {"decoded"}:
            return "decoded"
        return "mixed"

    def _chunked_saturation(self, codec, batch_size: int = 50_000) -> dict:
        self._compact_deleted()
        coordinates = vectors = total = 0
        worst = 0.0
        limit = 0
        for start in range(0, len(self._vectors), batch_size):
            report = saturation(codec, self._vectors[start : start + batch_size])
            coordinates += report["coordinates"]
            vectors += report["vectors"]
            total += report["total_coordinates"]
            worst = max(worst, report["worst_scale_ratio"])
            limit = report["limit"]
        return {
            "coordinates": coordinates,
            "vectors": vectors,
            "total_coordinates": total,
            "limit": limit,
            "worst_scale_ratio": worst,
        }

    def _chunked_reconstruction(self, codec, raw, batch_size: int = 50_000) -> dict | None:
        self._compact_deleted()
        count = 0
        squared = 0.0
        relative = 0.0
        max_abs = 0.0
        for start in range(0, len(raw), batch_size):
            indices = raw[start : start + batch_size]
            report = reconstruction(
                codec,
                [self._vectors[index] for index in indices],
                [self._codes[index] for index in indices],
            )
            if report is None:
                continue
            size = report["vectors"]
            count += size
            squared += report["rmse"] ** 2 * size
            relative += report["mean_relative_l2"] * size
            max_abs = max(max_abs, report["max_abs"])
        if not count:
            return None
        return {
            "vectors": count,
            "rmse": round(float(np.sqrt(squared / count)), 6),
            "mean_relative_l2": round(float(relative / count), 6),
            "max_abs": round(float(max_abs), 6),
        }

    def fit_report(self) -> dict:
        """Return the fit receipt for the current in-memory corpus."""
        self._compact_deleted()
        codec = self._codec
        if not self.compact or codec is None:
            return {
                "generation": self.fit_generation,
                "sha256": None,
                "basis": self._fit_basis(),
                "saturation": None,
                "reconstruction": None,
            }
        vector_basis = self._fit_basis()
        basis = (
            self.fit_basis
            if vector_basis == "decoded" and self.fit_basis
            else vector_basis
        )
        if vector_basis == "decoded" and self.fit_saturation is not None:
            measured = self.fit_saturation
            reconstructed = self.fit_reconstruction
        else:
            measured = (
                self._chunked_saturation(codec)
                if self._vectors
                else {
                    "coordinates": 0,
                    "vectors": 0,
                    "total_coordinates": 0,
                    "limit": 0,
                    "worst_scale_ratio": 0.0,
                }
            )
            raw = [
                index
                for index, source in enumerate(self._vector_basis)
                if source == "original"
            ]
            if raw and self._codes:
                reconstructed = self._chunked_reconstruction(codec, raw)
            else:
                reconstructed = None if basis == "decoded" else self.fit_reconstruction
        try:
            digest = fit_digest(codec)
        except RuntimeError:
            digest = None
        return {
            "generation": self.fit_generation,
            "sha256": digest,
            "basis": basis,
            "saturation": measured,
            "reconstruction": reconstructed,
        }

    def _needs_refit(self, vectors) -> bool:
        if not self.compact or self._codec is None:
            return False
        report = saturation(self._codec, vectors)
        total = report["total_coordinates"]
        if not total:
            return False
        fraction = report["coordinates"] / total
        if fraction <= self.fit_saturation_threshold:
            return False
        message = (
            f"{self.compact_codec} fit generation {self.fit_generation} clips "
            f"{report['coordinates']} of {total} coordinates "
            f"(worst scale ratio {report['worst_scale_ratio']}); "
            f"fit_policy={self.fit_policy}"
        )
        if self.fit_policy == "ignore":
            return False
        if self.fit_policy == "error":
            raise FitSaturationError(message)
        if self.fit_policy == "warn":
            if self._fit_warned_generation != self.fit_generation:
                warnings.warn(message, FitSaturationWarning, stacklevel=3)
                self._fit_warned_generation = self.fit_generation
            return False
        return True

    def apply_compact_lane(self, settings: dict) -> None:
        """Apply compact codec settings to a new, still-unfitted store."""
        if not self.compact:
            raise ValueError("apply_compact_lane requires a compact store")
        if not isinstance(settings, dict):
            raise ValueError("compact lane settings must be a mapping")
        codec_name = settings.get("compact_codec")
        compact_bits = settings.get("compact_bits")
        residual_bits = settings.get("residual_bits", 0)
        if not isinstance(codec_name, str) or not codec_name:
            raise ValueError("compact lane settings need a codec")
        if isinstance(compact_bits, bool) or not isinstance(compact_bits, int):
            raise ValueError("compact lane bits must be an integer")
        if isinstance(residual_bits, bool) or not isinstance(residual_bits, int):
            raise ValueError("compact lane residual bits must be an integer")
        make_codec(codec_name, self.dim, compact_bits, residual_bits)
        self.compact_codec = codec_name
        self.compact_bits = compact_bits
        self.residual_bits = residual_bits
        self._codec = None
        self.fit_generation = 0
        self.fit_sha256 = None
        self.fit_basis = None
        self.fit_saturation = None
        self.fit_reconstruction = None
        self._fit_warned_generation = None
        self.mark_dirty()

    def refit(self, vectors=None) -> dict:
        """Refit the codec, re-encode every vector, and save atomically."""
        if not self.compact:
            raise ValueError("refit requires a compact store")
        self._require_vectors("refit")
        self._compact_deleted()
        self.mark_dirty()
        self._invalidate_vector_cache()
        self._invalidate_code_cache()
        if vectors is not None:
            array = np.asarray(vectors)
            if array.dtype.kind != "f":
                array = array.astype(np.float64)
            if array.shape != (len(self), self.dim):
                raise ValueError(
                    f"refit vectors must have shape ({len(self)}, {self.dim})"
                )
            self.vector_dtype = array.dtype
            self._vectors = [array[index].copy() for index in range(len(array))]
            self._vector_basis = ["original"] * len(array)
        before = self.fit_report()
        self.fit_saturation = None
        self.fit_reconstruction = None
        self.fit_basis = None
        if not self._vectors:
            self._codec = None
            self._codes = []
            self.fit_generation += 1
            self.fit_sha256 = None
            self.fit_basis = "empty"
            self._fit_warned_generation = None
            self._dirty = True
            if self.path is not None:
                self.save()
            after = self.fit_report()
            self.fit_sha256 = after["sha256"]
            self.fit_basis = after["basis"]
            self.fit_saturation = after["saturation"]
            self.fit_reconstruction = after["reconstruction"]
            return {
                "count": 0,
                "fit_generation": self.fit_generation,
                "fit_sha256": self.fit_sha256,
                "fit_basis": self.fit_basis,
                "before": before,
                "after": after,
                "saved": self.path is not None,
            }
        codec = make_codec(
            self.compact_codec,
            self.dim,
            self.compact_bits,
            self.residual_bits,
        )
        codec.fit(np.asarray(self._vectors))
        codes = codec.encode_batch(self._vectors)
        self._codec = codec
        self._codes = [bytes(code) for code in codes]
        self._dirty = True
        self.fit_generation += 1
        self._fit_warned_generation = None
        after = self.fit_report()
        self.fit_sha256 = after["sha256"]
        self.fit_basis = after["basis"]
        self.fit_saturation = after["saturation"]
        self.fit_reconstruction = after["reconstruction"]
        if self.path is not None:
            self.save()
        return {
            "count": len(self._vectors),
            "fit_generation": self.fit_generation,
            "fit_sha256": self.fit_sha256,
            "fit_basis": self.fit_basis,
            "before": before,
            "after": after,
            "saved": self.path is not None,
        }

    def build_index(self) -> "MyceliumKV":
        self._ensure_index()
        return self

    def warm_search(self) -> "MyceliumKV":
        """Pay the first-search setup now instead of on the first query.

        For IVF indexes this builds the decoded order and the int8 scan matrix.
        A snapshot that persisted ``q8`` already skips both steps.
        """
        self._compact_deleted()
        if not self._key_to_id:
            return self
        if self.persist_index:
            self.mark_dirty()
        self._ensure_index()
        warm = getattr(self._index, "warm", None)
        if warm is not None:
            warm()
        return self

    def _append_records(self, records) -> None:
        if self.log_path is None:
            return
        append_records(
            self.log_path, records, fsync=self.fsync, state=self._wal_state
        )

    def _append_log(self, record: dict) -> None:
        self._append_records([record])

    def _replay_log(self, repair: bool = True) -> int:
        """Replay the WAL and record any repair on ``wal_repair``.

        Returns the number of applied records. ``wal_repair`` is ``None`` for a
        clean log, otherwise the report from
        :func:`mycelium.store.wal.read_records`. With ``repair=False`` the
        report carries ``deferred: true`` and the log is left untouched.
        """
        self.wal_repair = None
        if self.log_path is None or not self.log_path.exists():
            return 0
        report: dict = {}
        applied = 0
        for record in read_records(
            self.log_path, repair=repair, report=report, raw_codes=True
        ):
            if isinstance(self._vectors, _LazyDecodedVectors):
                self._materialize_vectors()
            operation = record.get("op")
            if operation == "put":
                self._put_array(
                    record["key"],
                    self._vector(record["vector"]),
                    record.get("payload"),
                    flush=False,
                )
            elif operation == "put_many":
                for item in record.get("items", []):
                    self._put_array(
                        item["key"],
                        self._vector(item["vector"]),
                        item.get("payload"),
                        flush=False,
                    )
            elif operation == "put_code":
                if self._codec is None:
                    raise ValueError("compact WAL record without a codec")
                code = code_bytes(record["code"])
                self._put_array(
                    record["key"],
                    self._codec.decode(code),
                    record.get("payload"),
                    flush=False,
                    code=code,
                    basis="decoded",
                )
            elif operation == "put_many_code":
                if self._codec is None:
                    raise ValueError("compact WAL record without a codec")
                items = record.get("items", [])
                codes = [code_bytes(item["code"]) for item in items]
                vectors = self._codec.decode_batch(codes)
                for item, vector, code in zip(items, vectors, codes):
                    self._put_array(
                        item["key"],
                        vector,
                        item.get("payload"),
                        flush=False,
                        code=code,
                        basis="decoded",
                    )
            elif operation == "delete":
                if record["key"] in self._key_to_id:
                    self._delete(record["key"], flush=False)
            elif operation == "delete_many":
                self._delete_keys(record.get("keys", []))
            elif operation == "batch":
                for item in record.get("items", []):
                    item_operation = item.get("op")
                    if item_operation == "put":
                        self._put_array(
                            item["key"],
                            self._vector(item["vector"]),
                            item.get("payload"),
                            flush=False,
                        )
                    elif item_operation == "put_code":
                        if self._codec is None:
                            raise ValueError("compact WAL record without a codec")
                        code = code_bytes(item["code"])
                        self._put_array(
                            item["key"],
                            self._codec.decode(code),
                            item.get("payload"),
                            flush=False,
                            code=code,
                            basis="decoded",
                        )
                    elif item_operation == "delete":
                        if item["key"] in self._key_to_id:
                            self._delete(item["key"], flush=False)
                    else:
                        raise ValueError(
                            f"unknown batch WAL operation: {item_operation}"
                        )
            applied += 1
        if self._tombstones:
            self._compact_deleted()
        if report:
            self.wal_repair = report
        if applied:
            self._dirty = True
            self.mark_dirty()
        return applied

    def put(self, key: str, vector, payload=None) -> "MyceliumKV":
        self._require_vectors("put")
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        payload = clone_payload(payload, f"payload for {key!r}")
        array = self._vector(vector, learn_dtype=True, copy=True)
        if self.compact and self._codec is not None and self._needs_refit(
            array[None, :]
        ):
            self._append_log(
                {
                    "op": "put",
                    "key": key,
                    "vector": array,
                    "payload": payload,
                }
            )
            self._put_array(
                key,
                array,
                payload,
                flush=False,
                code=None,
                basis="original",
                validated=True,
            )
            self.refit()
            return self
        code = None
        if self.compact and self._codec is not None:
            code = self._codec.encode(array)
            self._append_log(
                {
                    "op": "put_code",
                    "key": key,
                    "code": code,
                    "payload": payload,
                }
            )
        else:
            self._append_log(
                {
                    "op": "put",
                    "key": key,
                    "vector": array,
                    "payload": payload,
                }
            )
        return self._put_array(key, array, payload, code=code, validated=True)

    def _put_array(
        self,
        key,
        array,
        payload=None,
        flush: bool = True,
        code=None,
        basis: str = "original",
        validated: bool = False,
        index_payload: bool = True,
    ):
        self.mark_dirty()
        if not validated:
            payload = clone_payload(payload, f"payload for {key!r}")
        existing = key in self._key_to_id
        if existing:
            index = self._key_to_id[key]
            old_payload = self._payloads[index]
            self._vectors[index] = array
            self._vector_basis[index] = basis
            self._payloads[index] = payload
            if self.compact and self._codes is not None:
                self._codes[index] = code
                self._invalidate_code_cache()
            self._dirty = True
            self._update_vector_cache_row(index, array)
        else:
            old_payload = None
            self._key_to_id[key] = len(self._keys)
            self._keys.append(key)
            self._vectors.append(array)
            self._vector_basis.append(basis)
            self._payloads.append(payload)
            if self.compact and self._codes is not None:
                self._codes.append(code)
                self._invalidate_code_cache()
            if not self._dirty:
                if (
                    self.index_mode == "auto"
                    and self.index_name == "flat"
                    and len(self._vectors) >= AUTO_INDEX_THRESHOLD
                ):
                    self._dirty = True
                elif not isinstance(self._index, FlatIndex):
                    if len(self._vectors) == 1:
                        # An index warmed on an empty store has no fit yet.
                        self._dirty = True
                    else:
                        self._index.add(array[None, :], [key])
            self._append_vector_cache_row(array)
        if self._payload_index is not None and index_payload:
            if existing:
                self._payload_index.replace(key, old_payload, payload)
            else:
                self._payload_index.add(key, payload)
        self._bump_revision()
        if flush:
            self._maybe_flush()
        return self

    def _capture_old_payloads(self, keys) -> dict:
        if self._payload_index is None:
            return {}
        key_to_id = self._key_to_id
        payloads = self._payloads
        return {
            key: payloads[key_to_id[key]]
            for key in keys
            if key in key_to_id
        }

    def _apply_payload_index_batch(
        self,
        prepared_payloads,
        old_payloads: dict,
        changed=None,
        changed_by_key: dict | None = None,
    ) -> None:
        """Update the payload index for a bulk put with one ordered merge.

        ``changed`` is the field set the caller assigned; it lets the index
        skip diffing untouched fields. ``None`` diffs every field.
        ``changed_by_key`` carries one hint per owned transaction row and takes
        precedence; a row without a hint gets the full diff for that row.
        """
        index = self._payload_index
        if index is None:
            return
        final = dict(prepared_payloads)
        if not final:
            return
        replaced = [
            (key, old_payloads[key], payload)
            for key, payload in final.items()
            if key in old_payloads
        ]
        if replaced:
            if changed_by_key is not None:
                items = []
                for key, old, new in replaced:
                    fields = changed_by_key.get(key)
                    if fields is None:
                        old_map = old if isinstance(old, Mapping) else {}
                        new_map = new if isinstance(new, Mapping) else {}
                        fields = set(old_map) | set(new_map)
                    items.append((key, old, new, fields))
                index.replace_many_delta(items)
            elif changed is None:
                index.replace_many(replaced)
            else:
                index.replace_many_delta(
                    (key, old, new, changed) for key, old, new in replaced
                )
        if len(replaced) != len(final):
            new_keys = [key for key in final if key not in old_payloads]
            if new_keys:
                index.add_many(new_keys, [final[key] for key in new_keys])

    def _bump_revision(self) -> None:
        self._revision += 1
        self._exact_count_cache = None
        self._ordered_keys_cache = None
        self._bounds_cache = None
        self._separator_cache.clear()
        self._payload_columns = None

    @property
    def revision(self) -> int:
        return self._revision

    def ordered_keys(self, reverse: bool = False) -> list[str]:
        """Return keys in lexical order, reusing a cache until the next write."""
        if self._ordered_keys_cache is None:
            self._ordered_keys_cache = sorted(self._key_to_id)
        if reverse:
            return list(reversed(self._ordered_keys_cache))
        return self._ordered_keys_cache

    def key_bounds(self) -> tuple[str | None, str | None]:
        """Return the lowest and highest key, cached until the next write.

        A count only needs to know whether every key sits inside a window, so
        this answers that without building the sorted list ``ordered_keys``
        returns.
        """
        cached = self._bounds_cache
        if cached is None:
            keys = self._key_to_id
            cached = (min(keys), max(keys)) if keys else (None, None)
            self._bounds_cache = cached
        return cached

    def has_key_separator(self, separator: str) -> bool:
        """Return True when any key contains the separator, cached until a write."""
        cached = self._separator_cache.get(separator)
        if cached is None:
            cached = any(separator in key for key in self._key_to_id)
            self._separator_cache[separator] = cached
        return cached

    def _payload_ref(self, key: str):
        """Internal read-only payload reference; callers must not expose it."""
        return self._payloads[self._key_to_id[key]]

    def _vector_ref(self, key: str) -> np.ndarray:
        """Internal read-only vector reference; callers must not mutate it."""
        index = self._key_to_id[key]
        self._require_vectors("read a vector")
        return self._vectors[index]

    def payload_for_key(self, key: str):
        return clone_payload(self._payloads[self._key_to_id[key]])

    def vector_for_key(self, key: str, copy: bool = True):
        vector = self._vector_ref(key)
        return vector.copy() if copy else vector

    def put_many(self, keys, vectors, payloads=None, changed=None) -> "MyceliumKV":
        self._require_vectors("put_many")
        key_list = list(keys)
        array = np.asarray(vectors)
        shared = array is vectors or array.base is not None
        if array.dtype.kind != "f":
            array = array.astype(np.float64)
            shared = False
        elif array.dtype not in (np.float32, np.float64):
            array = array.astype(np.float32)
            shared = False
        if shared:
            array = array.copy()
        if array.ndim != 2 or array.shape[1] != self.dim:
            raise ValueError(f"expected an (N, {self.dim}) array")
        if len(key_list) != len(array):
            raise ValueError("keys must match the number of vectors")
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        if payloads is None:
            payloads = [None] * len(array)
        if len(payloads) != len(array):
            raise ValueError("payloads must match the number of vectors")
        payloads = [
            clone_payload(payload, f"payload for {key!r}")
            for key, payload in zip(key_list, payloads)
        ]
        if array.size and not np.all(np.isfinite(array)):
            raise ValueError("vector must contain finite values")
        if self.vector_dtype is None:
            self.vector_dtype = array.dtype
        elif array.dtype != self.vector_dtype:
            array = array.astype(self.vector_dtype)
        prepared = [
            (key, array[index], payload)
            for index, (key, payload) in enumerate(zip(key_list, payloads))
        ]
        old_payloads = self._capture_old_payloads(key_list)
        if self.compact and self._codec is not None and self._needs_refit(
            np.asarray([vector for _, vector, _ in prepared])
        ):
            self._append_log(
                {
                    "op": "put_many",
                    "items": [
                        {
                            "key": key,
                            "vector": vector,
                            "payload": payload,
                        }
                        for key, vector, payload in prepared
                    ],
                }
            )
            if self._matrix_cache is not None:
                self._reserve_matrix(len(self._vectors) + len(prepared))
            for key, vector, payload in prepared:
                self._put_array(
                    key,
                    vector,
                    payload,
                    flush=False,
                    code=None,
                    basis="original",
                    validated=True,
                    index_payload=False,
                )
            self._apply_payload_index_batch(
                ((key, payload) for key, _, payload in prepared),
                old_payloads,
                changed,
            )
            self.refit()
            return self
        codes = None
        if self.compact and self._codec is not None:
            codes = self._codec.encode_batch([vector for _, vector, _ in prepared])
            self._append_log(
                {
                    "op": "put_many_code",
                    "items": [
                        {
                            "key": key,
                            "code": code,
                            "payload": payload,
                        }
                        for (key, _, payload), code in zip(prepared, codes)
                    ],
                }
            )
        else:
            self._append_log(
                {
                    "op": "put_many",
                    "items": [
                        {
                            "key": key,
                            "vector": vector,
                            "payload": payload,
                        }
                        for key, vector, payload in prepared
                    ],
                }
            )
        # A batch may add or replace many vectors, so rebuild rather than
        # feeding single vectors into an index that may need a fit.
        self._dirty = True
        if self._matrix_cache is not None:
            self._reserve_matrix(len(self._vectors) + len(prepared))
        for position, (key, vector, payload) in enumerate(prepared):
            self._put_array(
                key,
                vector,
                payload,
                flush=False,
                code=codes[position] if codes is not None else None,
                validated=True,
                index_payload=False,
            )
        self._apply_payload_index_batch(
            ((key, payload) for key, _, payload in prepared), old_payloads, changed
        )
        self._maybe_flush()
        return self

    def write_batch(self, operations) -> dict:
        """Apply puts and deletes as one WAL frame and one in-memory commit."""
        return self._write_batch(operations, owned=False)

    def _write_batch_owned(self, operations) -> dict:
        """Apply a batch whose vectors and payloads are already owned copies.

        ``Transaction`` clones every vector and payload when it stages an
        operation. This internal door hands those copies to the store without
        cloning them a second time at commit. Public ``write_batch`` still
        copies at the boundary.
        """
        return self._write_batch(operations, owned=True)

    def _write_batch(self, operations, *, owned: bool) -> dict:
        """``write_batch`` with an already-owned batch.

        ``owned`` promises that keys are strings, vectors came back from
        ``_vector(..., copy=True)``, and payloads came from ``clone_payload``.
        """
        self._require_vectors("write_batch")
        if isinstance(operations, (str, bytes, Mapping)):
            raise TypeError("operations must be an iterable of mappings")
        prepared = []
        for position, operation in enumerate(operations):
            if not isinstance(operation, Mapping):
                raise TypeError(f"operation {position} must be a mapping")
            name = operation.get("op")
            if name == "put":
                key = operation.get("key")
                if not isinstance(key, str):
                    raise TypeError(f"operation {position} key must be a string")
                if owned:
                    array = operation.get("vector")
                    if not isinstance(array, np.ndarray):
                        array = self._vector(array, learn_dtype=True, copy=True)
                    elif self.vector_dtype is None:
                        # The transaction validated shape/finiteness with
                        # learn_dtype=False; learn the store dtype here once.
                        self.vector_dtype = array.dtype
                    elif array.dtype != self.vector_dtype:
                        array = array.astype(self.vector_dtype)
                    payload = operation.get("payload")
                else:
                    vector = operation.get("vector")
                    if vector is None:
                        vector = np.zeros(self.dim, dtype=float)
                    array = self._vector(vector, learn_dtype=True, copy=True)
                    payload = clone_payload(
                        operation.get("payload"), f"payload for {key!r}"
                    )
                prepared.append((True, key, array, payload))
            elif name == "delete":
                key = operation.get("key")
                if not isinstance(key, str):
                    raise TypeError(f"operation {position} key must be a string")
                prepared.append((False, key, None, None))
            else:
                raise ValueError(f"operation {position} has unknown op: {name!r}")
        return self._apply_prepared(prepared)

    def _write_put_rows(self, rows) -> dict:
        """Write owned put rows as one WAL frame.

        A row is ``(key, vector, payload)`` or ``(key, vector, payload,
        changed)``. A transaction stages exactly that shape, so this path skips
        building a mapping per row for the batch it is about to serialize
        anyway. ``changed`` names the payload fields the caller assigned.
        """
        self._require_vectors("write_batch")
        prepared = []
        changed_by_key = {}
        for position, row in enumerate(rows):
            if type(row) is not tuple or len(row) not in (3, 4):
                raise TypeError(
                    f"operation {position} must be a (key, vector, payload) "
                    "triple or a triple plus changed fields"
                )
            if len(row) == 4:
                key, array, payload, changed = row
                if changed is not None:
                    changed_by_key[key] = tuple(changed)
            else:
                key, array, payload = row
            if not isinstance(key, str):
                raise TypeError(f"operation {position} key must be a string")
            if not isinstance(array, np.ndarray):
                array = self._vector(array, learn_dtype=True, copy=True)
            elif self.vector_dtype is None:
                self.vector_dtype = array.dtype
            elif array.dtype != self.vector_dtype:
                array = array.astype(self.vector_dtype)
            prepared.append((True, key, array, payload))
        return self._apply_prepared(
            prepared, changed_by_key=changed_by_key or None
        )

    def _write_staged_puts(self, staged) -> dict:
        """Write a transaction's all-put staged mapping in one WAL frame.

        The mapping already owns its vectors and payloads, so the bulk path
        builds the WAL item dicts once and applies the rows directly. It
        avoids a second list of row tuples, a second list of ``prepared``
        tuples, and the generic prepared-apply bookkeeping.
        """
        self._require_vectors("write_batch")
        if self.compact:
            rows = [
                (
                    (key, operation[1], operation[2])
                    if len(operation) == 3
                    else (key, operation[1], operation[2], operation[3])
                )
                for key, operation in staged.items()
            ]
            return self._write_put_rows(rows)
        key_to_id = self._key_to_id
        payloads = self._payloads
        index = self._payload_index
        old_payloads = {}
        changed_by_key = {}
        items = []
        append_item = items.append
        vector_dtype = self.vector_dtype
        for position, (key, operation) in enumerate(staged.items()):
            if not isinstance(key, str):
                raise TypeError(f"operation {position} key must be a string")
            if (
                type(operation) is not tuple
                or len(operation) not in (3, 4)
                or operation[0] != "put"
            ):
                raise TypeError(
                    f"operation {position} must be a (key, vector, payload) "
                    "triple or a triple plus changed fields"
                )
            if len(operation) == 4 and operation[3] is not None:
                changed_by_key[key] = tuple(operation[3])
            array = operation[1]
            payload = operation[2]
            if not isinstance(array, np.ndarray):
                array = self._vector(array, learn_dtype=True, copy=True)
                vector_dtype = self.vector_dtype
            elif vector_dtype is None:
                vector_dtype = array.dtype
                self.vector_dtype = vector_dtype
            elif array.dtype != vector_dtype:
                array = array.astype(vector_dtype)
            if index is not None:
                existing = key_to_id.get(key)
                if existing is not None:
                    old_payloads[key] = payloads[existing]
            append_item(
                {"op": "put", "key": key, "vector": array, "payload": payload}
            )
        if not items:
            return {"written": 0, "deleted": 0, "count": len(self)}
        self._append_log({"op": "batch", "items": items})
        self._apply_put_mapping_items(
            items, old_payloads, changed_by_key or None
        )
        self._maybe_flush()
        return {"written": len(items), "deleted": 0, "count": len(self)}

    def _apply_put_mapping_items(
        self, items, old_payloads: dict, changed_by_key=None
    ) -> None:
        """Apply validated all-put WAL items in one array loop."""
        key_to_id = self._key_to_id
        keys = self._keys
        vectors = self._vectors
        bases = self._vector_basis
        payloads = self._payloads
        self.mark_dirty()
        dirty = self._dirty
        index = self._index
        flat_index = isinstance(index, FlatIndex)
        auto_flat = self.index_mode == "auto" and self.index_name == "flat"
        cache_present = self._matrix_cache is not None
        if cache_present and self._payload_index is not None:
            self._reserve_matrix(len(vectors) + len(items))
        for item in items:
            key = item["key"]
            array = item["vector"]
            payload = item["payload"]
            existing = key_to_id.get(key)
            if existing is not None:
                vectors[existing] = array
                bases[existing] = "original"
                payloads[existing] = payload
                dirty = True
                if cache_present:
                    self._update_vector_cache_row(existing, array)
            else:
                existing = len(keys)
                key_to_id[key] = existing
                keys.append(key)
                vectors.append(array)
                bases.append("original")
                payloads.append(payload)
                if not dirty:
                    if auto_flat and len(vectors) >= AUTO_INDEX_THRESHOLD:
                        dirty = True
                    elif not flat_index:
                        if len(vectors) == 1:
                            dirty = True
                        else:
                            index.add(array[None, :], [key])
                if cache_present:
                    self._append_vector_cache_row(array)
        self._dirty = dirty
        self._revision += len(items)
        self._exact_count_cache = None
        self._ordered_keys_cache = None
        self._bounds_cache = None
        self._separator_cache.clear()
        self._payload_columns = None
        payload_index = self._payload_index
        if payload_index is not None:
            if not old_payloads:
                payload_index.add_many(
                    [item["key"] for item in items],
                    [item["payload"] for item in items],
                )
            else:
                self._apply_payload_index_batch(
                    ((item["key"], item["payload"]) for item in items),
                    old_payloads,
                    changed_by_key=changed_by_key,
                )

    def _apply_prepared(self, prepared, changed_by_key=None) -> dict:
        """Encode and apply ``(is_put, key, vector, payload)`` rows."""
        if not prepared:
            return {"written": 0, "deleted": 0, "count": len(self)}
        puts = [item for item in prepared if item[0]]
        refit = False
        if puts and self.compact and self._codec is not None:
            refit = self._needs_refit(np.asarray([item[2] for item in puts]))
        codes = None
        if not refit and self.compact and self._codec is not None:
            encode = self._codec.encode
            codes = [encode(item[2]) if item[0] else None for item in prepared]

        items = []
        for index, (is_put, key, vector, payload) in enumerate(prepared):
            if not is_put:
                items.append({"op": "delete", "key": key})
            elif codes is None:
                items.append(
                    {
                        "op": "put",
                        "key": key,
                        "vector": vector,
                        "payload": payload,
                    }
                )
            else:
                items.append(
                    {
                        "op": "put_code",
                        "key": key,
                        "code": codes[index],
                        "payload": payload,
                    }
                )
        self._append_log({"op": "batch", "items": items})

        written = 0
        deleted = 0
        pending_deletes = []
        bulk_index = self._payload_index is not None and len(puts) == len(prepared)
        old_payloads = (
            self._capture_old_payloads(item[1] for item in prepared)
            if bulk_index
            else {}
        )
        if bulk_index and self._matrix_cache is not None:
            self._reserve_matrix(len(self._vectors) + len(puts))
        for index, (is_put, key, vector, payload) in enumerate(prepared):
            if is_put:
                if pending_deletes:
                    deleted += self._delete_keys(pending_deletes)
                    pending_deletes = []
                self._put_array(
                    key,
                    vector,
                    payload,
                    flush=False,
                    code=None if codes is None else codes[index],
                    basis="original",
                    validated=True,
                    index_payload=not bulk_index,
                )
                written += 1
            elif key in self._key_to_id:
                pending_deletes.append(key)
        if pending_deletes:
            deleted += self._delete_keys(pending_deletes)
        if bulk_index:
            self._apply_payload_index_batch(
                ((item[1], item[3]) for item in prepared),
                old_payloads,
                changed_by_key=changed_by_key,
            )
        if refit:
            self.refit()
        self._maybe_flush()
        return {"written": written, "deleted": deleted, "count": len(self)}

    def get(self, key: str):
        return self._get(key, owned=True)

    def _get_ref(self, key: str):
        """Internal read-only point; payload is a reference, not a copy."""
        return self._get(key, owned=False)

    def _get(self, key: str, *, owned: bool):
        try:
            index = self._key_to_id[key]
        except KeyError:
            raise KeyError(key) from None
        if not self.vectors_loaded:
            raise ValueError(
                "vectors are not loaded; reopen with load_vectors=True"
            )
        payload = self._payloads[index]
        if owned:
            payload = clone_payload(payload)
        return self._vectors[index].copy(), payload

    def get_many(self, keys):
        """Read keys in input order; return ``(vector, payload)`` or ``None``."""
        return self._get_many(keys, owned=True)

    def _get_many_refs(self, keys):
        """Internal read-only batch; payloads are references, not copies."""
        return self._get_many(keys, owned=False)

    def _payload_refs(self, keys):
        """Internal read-only batch of payload references, no vector copies.

        ``_get_many_refs`` copies each vector so a caller cannot touch stored
        state; a projection that only reads payload columns pays for that copy
        on every row. Callers must not mutate the returned payloads.
        """
        key_to_id = self._key_to_id
        payloads = self._payloads
        return [
            payloads[key_to_id[key]] if key in key_to_id else None for key in keys
        ]

    def _get_many(self, keys, *, owned: bool):
        key_to_id = self._key_to_id
        vectors = self._vectors
        payloads = self._payloads
        loaded = self.vectors_loaded
        results = []
        for key in keys:
            index = key_to_id.get(key)
            if index is None:
                results.append(None)
                continue
            if not loaded:
                raise ValueError(
                    "vectors are not loaded; reopen with load_vectors=True"
                )
            payload = payloads[index]
            if owned:
                payload = clone_payload(payload)
            results.append((vectors[index].copy(), payload))
        return results

    def delete(self, key: str) -> "MyceliumKV":
        self._require_vectors("delete")
        if key not in self._key_to_id:
            raise KeyError(key)
        self._append_log({"op": "delete", "key": key})
        return self._delete(key)

    def delete_many(self, keys) -> int:
        self._require_vectors("delete_many")
        key_list = list(dict.fromkeys(keys))
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        existing = [key for key in key_list if key in self._key_to_id]
        if not existing:
            return 0
        self._append_log({"op": "delete_many", "keys": existing})
        self._delete_keys(existing)
        self._maybe_flush()
        return len(existing)

    def _mark_deleted_indices(
        self, indices: set[int], *, payload_bulk: bool = False
    ) -> None:
        """Mark dense positions dead without shifting the row arrays."""
        keys = self._keys
        payloads = self._payloads
        key_to_id = self._key_to_id
        if self._payload_index is not None:
            if payload_bulk and (
                len(indices) * _PAYLOAD_INDEX_BULK_DELETE_DIVISOR
                >= len(keys)
            ):
                self._payload_index.remove_many(
                    (keys[index], payloads[index]) for index in indices
                )
            else:
                for index in indices:
                    self._payload_index.remove(keys[index], payloads[index])
        for index in indices:
            key_to_id.pop(keys[index], None)
            self._tombstones.add(index)
        self._revision += len(indices)
        self._exact_count_cache = None
        self._ordered_keys_cache = None
        self._bounds_cache = None
        self._separator_cache.clear()
        self._payload_columns = None
        self._dirty = True
        self._invalidate_vector_cache()
        if self.compact:
            self._invalidate_code_cache()
        self.mark_dirty()

    def _maybe_compact_deleted(self) -> None:
        if not self._tombstones:
            return
        threshold = max(
            _TOMBSTONE_MIN, len(self._keys) // _TOMBSTONE_DIVISOR
        )
        if len(self._tombstones) >= threshold:
            self._compact_deleted()

    def _compact_deleted(self) -> None:
        """Drop dead rows in original order and rebuild the dense row map."""
        dead = self._tombstones
        if not dead:
            return
        old_count = len(self._keys)
        keep = [index for index in range(old_count) if index not in dead]
        keys = self._keys
        self._keys = [keys[index] for index in keep]
        self._vectors = [self._vectors[index] for index in keep]
        self._vector_basis = [self._vector_basis[index] for index in keep]
        self._payloads = [self._payloads[index] for index in keep]
        if self.compact and self._codes is not None:
            self._codes = [self._codes[index] for index in keep]
        self._key_to_id = {
            key: position for position, key in enumerate(self._keys)
        }
        self._tombstones.clear()
        self._ordered_keys_cache = None
        self._bounds_cache = None
        self._separator_cache.clear()
        self._payload_columns = None
        self._invalidate_vector_cache()
        if self.compact:
            self._invalidate_code_cache()
        if isinstance(self._index, FlatIndex):
            self._index._vectors = self._vectors
            self._index._payloads = self._payloads
        else:
            self._dirty = True

    def _delete_keys(self, keys) -> int:
        """Delete present keys, deferring ordered compaction for point deletes."""
        key_to_id = self._key_to_id
        indices = {
            key_to_id[key]
            for key in keys
            if key in key_to_id
        }
        if not indices:
            return 0
        old_count = len(self._keys)
        self._mark_deleted_indices(indices, payload_bulk=True)
        if len(indices) * _SPARSE_DELETE_DIVISOR > old_count:
            self._compact_deleted()
        else:
            self._maybe_compact_deleted()
        return len(indices)

    def _drop_indices(self, indices: set[int]) -> None:
        """Compatibility helper: remove the given positions with compaction."""
        self._mark_deleted_indices(indices)
        self._compact_deleted()

    def _delete(self, key: str, flush: bool = True) -> "MyceliumKV":
        try:
            index = self._key_to_id[key]
        except KeyError:
            raise KeyError(key) from None
        self._mark_deleted_indices({index})
        self._maybe_compact_deleted()
        if flush:
            self._maybe_flush()
        return self

    def build_payload_index(self) -> dict:
        """Build the in-memory index; the next flush persists it."""
        self._compact_deleted()
        self._payload_index = PayloadIndex(self._keys, self._payloads)
        self.mark_dirty()
        return self.payload_index_stats()

    def payload_candidates(self, where):
        """Return an index candidate set, or ``None`` when a scan is needed."""
        self._compact_deleted()
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        return candidate_keys(where, self._payload_index)

    def exact_payload_candidates(self, where):
        """Return exact filter matches from the index, or ``None``."""
        if not is_plannable(where) or self._payload_index is None:
            return None
        return exact_candidate_keys(where, self._payload_index)

    def _exact_payload_row_ids(self, where):
        """Return exact filter matches as sorted row ids, or ``None``.

        This is the row-id counterpart of ``exact_payload_candidates`` for
        callers that rank a key subset. It builds the payload index lazily like
        ``payload_plan`` and returns ``None`` for conservative or unsupported
        shapes so the caller keeps the key-set path.
        """
        self._compact_deleted()
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        try:
            return exact_candidate_ids(
                where, self._payload_index, self._key_to_id
            )
        except KeyError:
            return None

    def payload_extreme(self, field, highest=False, where=None):
        """Answer ``min``/``max`` of a payload field from a loaded index.

        Returns ``EXTREME_UNKNOWN`` when the index is absent, the field holds
        mixed types, or the filter is not answered exactly, so the caller reads
        the rows instead.
        """
        index = self._payload_index
        if index is None:
            return EXTREME_UNKNOWN
        candidates = None
        if where is not None:
            _conservative, exact = self.payload_plan(where)
            if exact is None:
                return EXTREME_UNKNOWN
            candidates = exact
        return ordered_extreme(index, field, highest, candidates)

    def payload_plan(self, where):
        """Return ``(conservative_candidates, exact_matches)`` in one plan.

        A buildable payload index is created once. Exact plans return
        ``(None, exact)``; conservative plans return ``(candidates, None)``;
        unplannable predicates return ``(None, None)``.
        """
        self._compact_deleted()
        if not is_plannable(where):
            return None, None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        index = self._payload_index
        exact = exact_candidate_keys(where, index)
        if exact is not None:
            return None, exact
        return candidate_keys(where, index), None

    def payload_exact_count(self, where):
        """Return an exact filter count without materializing keys, or ``None``."""
        self._compact_deleted()
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        index = self._payload_index
        cache_key = canonical(where)
        cache = getattr(self, "_exact_count_cache", None)
        if cache is not None:
            cached_key, cached_revision, cached_index, cached_result = cache
            if (
                cached_revision == self._revision
                and cached_index is index
                and cached_key == cache_key
            ):
                return cached_result
        counted = _compound_payload_count(self, where, index, None, None)
        if counted is None:
            counted = exact_candidate_count(where, index)
        if counted is not None:
            self._exact_count_cache = (
                cache_key,
                self._revision,
                index,
                counted,
            )
        return counted

    def payload_exact_count_in_range(self, where, low, high):
        """Count exact filter matches in ``low <= key < high`` without keys."""
        self._compact_deleted()
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        counted = _compound_payload_count(
            self, where, self._payload_index, low, high
        )
        if counted is not None:
            return counted
        return exact_candidate_count_in_range(
            where, self._payload_index, low, high
        )

    def payload_estimate_count(self, where):
        """Bound a filter's match count without building a key set."""
        self._compact_deleted()
        if not is_plannable(where):
            return None
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        return estimate_candidate_count(where, self._payload_index)

    def payload_candidate_count(self, where):
        """Count a filter's index candidates without building a key set."""
        self._compact_deleted()
        if not is_plannable(where):
            return None
        index = self._payload_index
        if index is None:
            index = PayloadIndex(self._keys, self._payloads)
        counted = candidate_count(where, index)
        if counted is not None:
            if self._payload_index is None:
                self._payload_index = index
            return counted
        candidates = candidate_keys(where, index)
        if candidates is None:
            return None
        return len(candidates)

    def payload_field_kinds(self, field):
        """Return the value kinds held for one payload field.

        A range is only safe to push into the index when the field holds a
        single kind, because the index orders same-kind values.
        """
        self._compact_deleted()
        if self._payload_index is None:
            self._payload_index = PayloadIndex(self._keys, self._payloads)
            self.mark_dirty()
        return self._payload_index.field_kinds(field)

    def payload_columns(self) -> PayloadColumns:
        """Return the revision-scoped column views over stored payloads."""
        self._compact_deleted()
        if self._payload_columns is None:
            self._payload_columns = PayloadColumns(self)
        return self._payload_columns

    def payload_index_stats(self) -> dict:
        self._compact_deleted()
        if self._payload_index is None:
            return {"built": False}
        return {"built": True, **self._payload_index.stats()}

    def nearest(self, vector, k: int = 10, keys=None, **search_kwargs) -> list[Match]:
        return self._nearest(
            vector, k=k, keys=keys, owned=True, **search_kwargs
        )

    def _nearest_refs(
        self, vector, k: int = 10, keys=None, **search_kwargs
    ) -> list[Match]:
        """Internal read-only search; payloads are references, not copies."""
        return self._nearest(
            vector, k=k, keys=keys, owned=False, **search_kwargs
        )

    def _nearest(
        self, vector, k: int, keys, owned: bool, **search_kwargs
    ) -> list[Match]:
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        self._compact_deleted()
        if not self._key_to_id:
            return []
        query = self._vector(vector, learn_dtype=False)
        if keys is not None:
            if not self.vectors_loaded or not self._vectors:
                raise ValueError(
                    "nearest(keys=...) requires loaded vectors; "
                    "reopen with load_vectors=True"
                )
            id_list = sorted(
                {self._key_to_id[key] for key in keys if key in self._key_to_id}
            )
            if not id_list:
                return []
            if isinstance(self._vectors, _LazyDecodedVectors):
                matrix, norms = self._lazy_subset_matrix(id_list)
                positions, distances = l2.nearest_arrays(
                    matrix, query, k, norms=norms
                )
                rows = [id_list[int(position)] for position in positions]
            else:
                matrix, norms = self._vector_matrix()
                ids = np.asarray(id_list, dtype=np.int64)
                positions, distances = l2.nearest_subset_arrays(
                    matrix, ids, query, k, norms=norms
                )
                rows = [int(ids[int(position)]) for position in positions]
            matches = []
            for index, distance in zip(rows, distances):
                payload = self._payloads[index]
                if owned:
                    payload = clone_payload(payload)
                matches.append(Match(self._keys[index], float(distance), payload))
            return matches
        if self._flat_fast_path():
            if search_kwargs:
                raise TypeError(
                    "flat search does not accept index keyword arguments: "
                    + ", ".join(sorted(search_kwargs))
                )
            matrix, norms = self._vector_matrix()
            ids, distances = l2.nearest_arrays(
                matrix, query, k, norms=norms
            )
            matches = []
            for i, distance in zip(ids, distances):
                index = int(i)
                payload = self._payloads[index]
                if owned:
                    payload = clone_payload(payload)
                matches.append(Match(self._keys[index], float(distance), payload))
            return matches
        self._ensure_index()
        ids, distances = self._index.search(query, k=k, **search_kwargs)
        matches = []
        for i, distance in zip(ids, distances):
            index = int(i)
            payload = self._payloads[index]
            if owned:
                payload = clone_payload(payload)
            matches.append(Match(self._keys[index], float(distance), payload))
        return matches

    def nearest_batch_keys(self, queries, k: int, keys=None, **search_kwargs):
        """Rank a key subset for several queries without gathering candidate rows.

        The native float32 batch subset scan reads candidate rows in place. The
        non-native fallback keeps one candidate copy for the Python batch scan.
        Index search options are accepted for parity with ``nearest_batch()``;
        the subset scan is exact and does not use an index.
        """
        return self._nearest_batch_keys(
            queries,
            k,
            keys=keys,
            owned=True,
            unique_keys=False,
            **search_kwargs,
        )

    def _nearest_batch_keys_refs(
        self,
        queries,
        k: int,
        keys=None,
        *,
        unique_keys: bool = False,
        **search_kwargs,
    ):
        """Internal read-only keyed batch search; payloads are references."""
        return self._nearest_batch_keys(
            queries,
            k,
            keys=keys,
            owned=False,
            unique_keys=unique_keys,
            **search_kwargs,
        )

    def _nearest_batch_ids(
        self, queries, k: int, ids, *, owned: bool, **search_kwargs
    ):
        """Rank an already-resolved sorted row-id subset.

        Filtered batch search resolves exact payload-index matches directly to
        row ids, so it does not need to build a key set or map keys back to ids.
        """
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        queries = list(queries)
        if not queries or not self._key_to_id:
            return [[] for _ in queries]
        id_array = np.asarray(ids, dtype=np.int64)
        if id_array.ndim != 1:
            raise ValueError("ids must be one-dimensional")
        if not len(id_array):
            return [[] for _ in queries]
        vectors = [
            self._vector(query, learn_dtype=False) for query in queries
        ]
        if not self.vectors_loaded or not self._vectors:
            raise ValueError(
                "nearest(keys=...) requires loaded vectors; "
                "reopen with load_vectors=True"
            )
        return self._nearest_batch_rank(
            vectors, k, id_array, owned=owned
        )

    def _nearest_batch_rank(
        self, vectors, k: int, ids, *, owned: bool
    ):
        if isinstance(self._vectors, _LazyDecodedVectors):
            id_list = ids.tolist()
            matrix, norms = self._lazy_subset_matrix(id_list)
            raw = l2.nearest_batch_arrays(
                matrix, vectors, k, norms=norms
            )
        else:
            matrix, norms = self._vector_matrix()
            raw = l2.nearest_batch_subset_arrays(
                matrix, ids, vectors, k, norms=norms
            )
        return self._nearest_batch_mapped(raw, ids, owned=owned)

    def _nearest_batch_mapped(self, raw, ids, *, owned: bool):
        all_keys = self._keys
        payloads = self._payloads
        result = []
        for positions, distances in raw:
            if hasattr(positions, "tolist"):
                positions = positions.tolist()
            if hasattr(distances, "tolist"):
                distances = distances.tolist()
            if ids is None:
                result.append(
                    [
                        Match(
                            all_keys[position],
                            distance,
                            (
                                clone_payload(payloads[position])
                                if owned
                                else payloads[position]
                            ),
                        )
                        for position, distance in zip(positions, distances)
                    ]
                )
            else:
                rows = [int(ids[position]) for position in positions]
                result.append(
                    [
                        Match(
                            all_keys[row],
                            distance,
                            (
                                clone_payload(payloads[row])
                                if owned
                                else payloads[row]
                            ),
                        )
                        for row, distance in zip(rows, distances)
                    ]
                )
        return result

    def _nearest_batch_keys(
        self,
        queries,
        k: int,
        keys,
        *,
        owned: bool,
        unique_keys: bool,
        **search_kwargs,
    ):
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        queries = list(queries)
        self._compact_deleted()
        if not queries or not self._key_to_id:
            return [[] for _ in queries]
        vectors = [
            self._vector(query, learn_dtype=False) for query in queries
        ]
        if not self.vectors_loaded or not self._vectors:
            raise ValueError(
                "nearest(keys=...) requires loaded vectors; "
                "reopen with load_vectors=True"
            )
        if keys is None:
            matrix, norms = self._vector_matrix()
            raw = l2.nearest_batch_arrays(matrix, vectors, k, norms=norms)
            return self._nearest_batch_mapped(raw, None, owned=owned)
        id_map = self._key_to_id
        if unique_keys or isinstance(keys, (set, frozenset)):
            id_list = sorted(id_map[key] for key in keys if key in id_map)
        else:
            id_list = sorted(
                {id_map[key] for key in keys if key in id_map}
            )
        if not id_list:
            return [[] for _ in queries]
        ids = np.asarray(id_list, dtype=np.int64)
        return self._nearest_batch_rank(vectors, k, ids, owned=owned)

    def nearest_batch(self, queries, k: int = 1, **search_kwargs):
        """Search several queries while sharing one warmed index."""
        return self._nearest_batch(
            queries, k=k, owned=True, **search_kwargs
        )

    def _nearest_batch_refs(self, queries, k: int = 1, **search_kwargs):
        """Internal read-only batch search; payloads are references."""
        return self._nearest_batch(
            queries, k=k, owned=False, **search_kwargs
        )

    def _nearest_batch(self, queries, k: int, *, owned: bool, **search_kwargs):
        self._compact_deleted()
        vectors = [
            self._vector(query, learn_dtype=False) for query in queries
        ]
        if not vectors:
            return []

        def matches(ids, distances):
            rows = []
            for i, distance in zip(ids, distances):
                index = int(i)
                payload = self._payloads[index]
                if owned:
                    payload = clone_payload(payload)
                rows.append(
                    Match(self._keys[index], float(distance), payload)
                )
            return rows

        if self._flat_fast_path():
            if search_kwargs:
                raise TypeError(
                    "flat search does not accept index keyword arguments: "
                    + ", ".join(sorted(search_kwargs))
                )
            matrix, norms = self._vector_matrix()
            raw = l2.nearest_batch_arrays(
                matrix, vectors, k, norms=norms
            )
            return [matches(ids, distances) for ids, distances in raw]
        self._ensure_index()
        batch = getattr(self._index, "search_batch", None)
        if batch is None:
            nearest = self.nearest if owned else self._nearest_refs
            return [nearest(vector, k=k, **search_kwargs) for vector in vectors]
        raw = batch(vectors, k=k, **search_kwargs)
        return [matches(ids, distances) for ids, distances in raw]

    def __len__(self) -> int:
        return len(self._key_to_id)

    def __contains__(self, key: str) -> bool:
        return key in self._key_to_id

    def key_membership(self) -> dict:
        """The committed key mapping, for read-only batch membership checks."""
        return self._key_to_id

    def keys(self) -> list[str]:
        return list(self._key_to_id)

    def items(self):
        self._require_vectors("iterate items")
        for key, index in self._key_to_id.items():
            yield (
                key,
                self._vectors[index].copy(),
                clone_payload(self._payloads[index]),
            )

    def iter_payloads(self):
        for key, index in self._key_to_id.items():
            yield key, clone_payload(self._payloads[index])

    def _iter_payload_refs(self):
        """Internal zero-copy payload iteration; callers must not expose it."""
        for key, index in self._key_to_id.items():
            yield key, self._payloads[index]

    def flush(self, path=None) -> Path:
        if not self.vectors_loaded:
            self._require_vectors("flush")
        target = Path(path) if path is not None else self.path
        if target is None:
            raise ValueError("no path configured; call save(path) or set path=")
        if target == self.path and target.exists() and not self.is_dirty():
            return target
        self._require_vectors("flush")
        self._compact_deleted()
        for key, payload in zip(self._keys, self._payloads):
            validate_payload(payload, f"payload for {key!r}")
        target.parent.mkdir(parents=True, exist_ok=True)
        meta = {
            "version": SNAPSHOT_VERSION,
            "dim": self.dim,
            "space": self.space,
            "metric": self.metric,
            "index": self.index_name,
            "index_mode": self.index_mode,
            "index_resolved": self.index_name,
            "index_kwargs": self.index_kwargs,
            "count": len(self._keys),
            "vector_dtype": str(self.vector_dtype or np.dtype(np.float32)),
            "persist_index": self.persist_index,
            "persist_q8": self.persist_q8,
            "keys": self._keys,
            "payloads": self._payloads,
            "lane_visibility": self.lane_visibility,
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        arrays: dict = {}
        if self.compact:
            self._invalidate_code_cache()
            codec = self._codec
            if codec is None:
                codec = make_codec(
                    self.compact_codec,
                    self.dim,
                    self.compact_bits,
                    self.residual_bits,
                )
                if self._vectors:
                    codec.fit(np.asarray(self._vectors))
                    self._codec = codec
            if self._vectors:
                if self._codes is None or len(self._codes) != len(self._vectors):
                    self._codes = [None] * len(self._vectors)
                missing = [
                    index for index, code in enumerate(self._codes) if code is None
                ]
                if missing:
                    fresh = codec.encode_batch([self._vectors[index] for index in missing])
                    for index, code in zip(missing, fresh):
                        self._codes[index] = code
                codes = np.empty((len(self._codes), codec.nbytes), dtype=np.uint8)
                for index, code in enumerate(self._codes):
                    codes[index] = np.frombuffer(code, dtype=np.uint8)
                arrays["codes"] = codes
                if hasattr(codec, "fit_arrays"):
                    center, scale = codec.fit_arrays()
                elif hasattr(codec, "base"):
                    center = codec.base.center
                    scale = codec.base.scale
                else:
                    center = codec.center
                    scale = codec.scale
                arrays["compact_center"] = np.asarray(center, dtype=np.float32)
                arrays["compact_scale"] = np.asarray(scale, dtype=np.float32)
            else:
                self._codes = []
                arrays["codes"] = np.empty((0, codec.nbytes), dtype=np.uint8)
            report = self.fit_report()
            self.fit_sha256 = report["sha256"]
            self.fit_basis = report["basis"]
            self.fit_saturation = report["saturation"]
            self.fit_reconstruction = report["reconstruction"]
            meta["compact"] = {
                "codec": codec.codec_id,
                "base_bits": self.compact_bits,
                "residual_bits": self.residual_bits,
                "nbytes": codec.nbytes,
                "fit_generation": self.fit_generation,
                "fit_sha256": self.fit_sha256,
                "fit_basis": self.fit_basis,
                "saturation": self.fit_saturation,
                "reconstruction": self.fit_reconstruction,
            }
            lane_selection = getattr(self, "lane_selection", None)
            if lane_selection is not None:
                meta["compact"]["lane_selection"] = lane_selection
        else:
            vector_dtype = self.vector_dtype or np.dtype(np.float32)
            arrays["vectors"] = (
                np.asarray(self._vectors, dtype=vector_dtype)
                if self._vectors
                else np.empty((0, self.dim), dtype=vector_dtype)
            )
        index_meta: dict = {}
        index_arrays: dict = {}
        if self.persist_index and not self._dirty and self._index is not None:
            state = self._index.state_dict()
            if state:
                for key, value in state.items():
                    if isinstance(value, np.ndarray):
                        index_arrays[f"idx_{key}"] = value
                    else:
                        index_meta[key] = value
        payload_index_arrays = {}
        if self._payload_index is not None:
            payload_index_arrays["payload_index"] = np.frombuffer(
                self._payload_index.to_binary(
                    self._keys, _payload_digest(self._keys, self._payloads)
                ),
                dtype=np.uint8,
            )
        temporary = target.parent / (target.name + ".tmp")
        try:
            members = {
                "meta": np.array(json.dumps(meta, allow_nan=False)),
                "index_meta": np.array(json.dumps(index_meta, allow_nan=False)),
                **arrays,
                **index_arrays,
                **payload_index_arrays,
            }
            with open(temporary, "wb") as handle:
                with zipfile.ZipFile(
                    handle,
                    "w",
                    compression=zipfile.ZIP_DEFLATED,
                    compresslevel=self.snapshot_compresslevel,
                ) as archive:
                    for name, value in members.items():
                        with archive.open(f"{name}.npy", "w") as member:
                            np.lib.format.write_array(
                                member, np.asanyarray(value), allow_pickle=False
                            )
                handle.flush()
                if self.fsync:
                    os.fsync(handle.fileno())
            os.replace(temporary, target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        if self.fsync:
            fsync_directory(target.parent)
        self.path = target
        self._mark_saved()
        if self.log_enabled:
            if not self._log_path_explicit:
                self.log_path = target.parent / (target.name + ".wal")
            if self.log_path is not None:
                with open(self.log_path, "wb") as log_handle:
                    log_handle.flush()
                    if self.fsync:
                        os.fsync(log_handle.fileno())
        return target

    def save(self, path=None) -> Path:
        return self.flush(path)

    @classmethod
    def from_portable(cls, path, **overrides) -> "MyceliumKV":
        from ..portable_reader import load_portable

        return load_portable(path).to_store(**overrides)

    @classmethod
    def load(
        cls,
        path,
        repair_wal: bool = True,
        load_vectors: bool = True,
        **overrides,
    ) -> "MyceliumKV":
        """Load a snapshot from ``path``.

        ``load_vectors=False`` is a search-oriented load for graph snapshots.
        It requires a persisted graph index blob and an empty WAL. It skips
        vector materialization, so ``get()`` and ``nearest(keys=...)`` fail
        until the snapshot is reopened with ``load_vectors=True``. A compact
        graph snapshot with a persisted index and an empty WAL decodes codes on
        demand and materializes vectors only for mutation or filtered scans.
        """
        source = Path(path)
        lazy_vectors = False
        lazy_vectors_dtype = None
        with _open_snapshot(source) as data:
            meta = json.loads(str(data["meta"]))
            if not isinstance(meta, dict):
                raise ValueError("snapshot metadata must be an object")
            dim_meta = meta.get("dim")
            if (
                isinstance(dim_meta, bool)
                or not isinstance(dim_meta, int)
                or dim_meta <= 0
            ):
                raise ValueError("snapshot dim must be a positive integer")
            count_meta = meta.get("count")
            if (
                isinstance(count_meta, bool)
                or not isinstance(count_meta, int)
                or count_meta < 0
            ):
                raise ValueError("snapshot count must be a non-negative integer")
            keys_meta = meta.get("keys")
            if not isinstance(keys_meta, list) or any(
                not isinstance(key, str) for key in keys_meta
            ):
                raise ValueError("snapshot keys must be a list of strings")
            if len(set(keys_meta)) != len(keys_meta):
                raise ValueError("snapshot keys must be unique")
            payloads_meta = meta.get("payloads")
            if not isinstance(payloads_meta, list) or len(payloads_meta) != len(
                keys_meta
            ):
                raise ValueError("snapshot payloads do not match keys")
            index_kwargs = meta.get("index_kwargs", {})
            if not isinstance(index_kwargs, dict):
                raise ValueError("snapshot index_kwargs must be an object")
            if any(not isinstance(key, str) for key in index_kwargs):
                raise ValueError("snapshot index kwargs keys must be strings")
            unknown_index_kwargs = sorted(
                set(index_kwargs) - INDEX_KWARG_NAMES
            )
            if unknown_index_kwargs:
                raise ValueError(
                    "snapshot has unsupported index kwargs: "
                    + ", ".join(unknown_index_kwargs)
                )
            if any(
                isinstance(value, float) and not math.isfinite(value)
                for value in index_kwargs.values()
            ):
                raise ValueError("snapshot index kwargs must be finite")
            compact_meta = meta.get("compact") or {}
            if not isinstance(compact_meta, dict):
                raise ValueError("snapshot compact metadata must be an object")
            lane_selection_meta = compact_meta.get("lane_selection")
            if lane_selection_meta is not None and not isinstance(
                lane_selection_meta, dict
            ):
                raise ValueError(
                    "snapshot lane_selection metadata must be an object"
                )
            compact_name = compact_meta.get("codec", "packed-residual-e8")
            if compact_name == "e8_residual":
                compact_name = "packed-residual-e8"
            index_meta = (
                json.loads(str(data["index_meta"]), parse_constant=_reject_constant)
                if "index_meta" in data.files
                else {}
            )
            if not isinstance(index_meta, dict):
                raise ValueError("snapshot index metadata must be an object")
            index_arrays = {
                key[4:]: data[key]
                for key in data.files
                if key.startswith("idx_")
            }
            lazy_candidate = (
                load_vectors
                and index_meta.get("type") == "graph"
                and "index_blob" in index_arrays
                and bool(compact_meta)
                and "codes" in data.files
            )
            if lazy_candidate:
                wal_path = source.parent / (source.name + ".wal")
                if wal_path.exists() and wal_path.stat().st_size:
                    lazy_candidate = False
            compact_codes = None
            compact_codec = None
            if not load_vectors:
                if (
                    index_meta.get("type") != "graph"
                    or "index_blob" not in index_arrays
                ):
                    raise ValueError(
                        "load_vectors=False requires a graph snapshot with a "
                        "persisted index blob"
                    )
                wal_path = source.parent / (source.name + ".wal")
                if wal_path.exists() and wal_path.stat().st_size:
                    raise ValueError(
                        "load_vectors=False cannot replay a non-empty WAL"
                    )
                vectors = None
            else:
                if "codes" in data.files:
                    codes = np.asarray(data["codes"], dtype=np.uint8)
                    if len(codes):
                        codec = make_codec(
                            compact_name,
                            dim_meta,
                            compact_meta.get("base_bits", 6),
                            compact_meta.get("residual_bits", 5),
                        )
                        center = np.asarray(data["compact_center"], dtype=float)
                        scale = np.asarray(data["compact_scale"], dtype=float)
                        codec.load_fit({"center": center, "scale": scale})
                        declared = compact_meta.get("nbytes")
                        if declared is not None and int(declared) != codec.nbytes:
                            raise ValueError(
                                "snapshot compact nbytes does not match the codec width"
                            )
                        if codes.ndim != 2 or codes.shape[1] != codec.nbytes:
                            raise ValueError(
                                "snapshot codes width does not match the codec width"
                            )
                        compact_codes = [bytes(row) for row in codes]
                        compact_codec = codec
                        if lazy_candidate:
                            if not (
                                np.all(np.isfinite(center))
                                and np.all(np.isfinite(scale))
                            ):
                                raise ValueError(
                                    "snapshot vectors contain non-finite values"
                                )
                            if len(compact_codes) != count_meta:
                                raise ValueError("snapshot count mismatch")
                            vectors = None
                            lazy_vectors = True
                        else:
                            vectors = codec.decode_batch(compact_codes)
                    else:
                        compact_codes = []
                        vectors = np.empty((0, dim_meta), dtype=float)
                else:
                    vectors = np.asarray(data["vectors"])
                    if vectors.dtype.kind != "f":
                        vectors = vectors.astype(np.float64)
                    elif vectors.dtype not in (np.float32, np.float64):
                        vectors = vectors.astype(np.float32)
                declared_dtype = meta.get("vector_dtype")
                if declared_dtype in ("float32", "float64"):
                    if lazy_vectors:
                        lazy_vectors_dtype = np.dtype(declared_dtype)
                    else:
                        vectors = vectors.astype(
                            np.dtype(declared_dtype), copy=False
                        )
            payload_index_raw = (
                data["payload_index"].copy()
                if load_vectors and "payload_index" in data.files
                else None
            )
        if meta.get("version") != SNAPSHOT_VERSION:
            raise ValueError("unsupported snapshot version")
        if len(keys_meta) != count_meta:
            raise ValueError("snapshot count mismatch")
        if vectors is not None:
            if vectors.ndim != 2 or vectors.shape[1] != dim_meta:
                raise ValueError("snapshot vectors do not match dim")
            if len(vectors) != count_meta:
                raise ValueError("snapshot count mismatch")
            if not np.all(np.isfinite(vectors)):
                raise ValueError("snapshot vectors contain non-finite values")
        stored_visibility = normalize_visibility(meta.get("lane_visibility", "public"))
        requested_visibility = overrides.pop("lane_visibility", None)
        if requested_visibility is not None:
            requested_visibility = normalize_visibility(requested_visibility)
            if requested_visibility != stored_visibility:
                raise ValueError(
                    f"snapshot lane visibility is {stored_visibility!r}, not "
                    f"{requested_visibility!r}; visibility is fixed for an "
                    "existing database - pass release_lane=True to "
                    "export_portable to publish a private lane without "
                    "rewriting the source"
                )
        options = {
            "dim": dim_meta,
            "index": meta.get("index_mode", meta["index"]),
            "metric": meta["metric"],
            "space": meta.get("space"),
            "path": source,
            "auto_flush": True,
            "compact": bool(compact_meta),
            "compact_codec": compact_name,
            "compact_bits": compact_meta.get("base_bits", 6),
            "residual_bits": compact_meta.get("residual_bits", 5),
            "lane_visibility": stored_visibility,
            "persist_q8": bool(meta.get("persist_q8", True)),
            **index_kwargs,
        }
        options.update(overrides)
        store = cls(**options)
        store._keys = list(keys_meta)
        store.snapshot_count = count_meta
        store._key_to_id = {key: index for index, key in enumerate(store._keys)}
        store.vectors_loaded = load_vectors
        if lazy_vectors:
            store.vector_dtype = (
                lazy_vectors_dtype
                if lazy_vectors_dtype is not None
                else np.dtype("float64")
            )
        else:
            store.vector_dtype = (
                vectors.dtype if vectors is not None else np.dtype("float32")
            )
        if lazy_vectors:
            store._vectors = _LazyDecodedVectors(
                compact_codes, compact_codec, dtype=lazy_vectors_dtype
            )
        elif vectors is not None:
            store._vectors = [
                vectors[index] for index in range(len(vectors))
            ]
        else:
            store._vectors = []
        if vectors is not None and len(vectors):
            matrix = np.ascontiguousarray(vectors)
            store._matrix_cache = matrix
            store._matrix_norms = None
            store._matrix_rows = len(matrix)
        else:
            store._matrix_cache = None
            store._matrix_norms = None
            store._matrix_rows = 0
        store.index_name = meta.get("index_resolved") or store._resolved_index_name()
        if (
            store.index_mode == "auto"
            and store.index_name == "flat"
            and len(store._vectors) >= AUTO_INDEX_THRESHOLD
        ):
            store.index_name = store._resolved_index_name()
        store._payloads = list(payloads_meta)
        store._bump_revision()
        if payload_index_raw is not None:
            try:
                payload_digest = _payload_digest(store._keys, store._payloads)
                if (
                    isinstance(payload_index_raw, np.ndarray)
                    and payload_index_raw.dtype == np.uint8
                ):
                    store._payload_index = PayloadIndex.from_binary(
                        store._keys,
                        payload_index_raw.tobytes(),
                        payload_sha256=payload_digest,
                    )
                else:
                    payload_index_meta = json.loads(
                        str(payload_index_raw), parse_constant=_reject_constant
                    )
                    if (
                        isinstance(payload_index_meta, Mapping)
                        and payload_index_meta.get("payload_sha256")
                        == payload_digest
                    ):
                        store._payload_index = PayloadIndex.from_state(
                            store._keys, payload_index_meta
                        )
            except (ValueError, TypeError, KeyError):
                store._payload_index = None
        store._codec = compact_codec
        store._vector_basis = (
            ["decoded"] * len(store._vectors)
            if compact_meta and load_vectors
            else ["original"] * len(store._vectors)
        )
        store.fit_generation = int(compact_meta.get("fit_generation") or 0)
        store.fit_sha256 = compact_meta.get("fit_sha256")
        store.fit_basis = compact_meta.get("fit_basis") or (
            "decoded" if compact_meta else "original"
        )
        store.fit_saturation = compact_meta.get("saturation")
        store.fit_reconstruction = compact_meta.get("reconstruction")
        store.lane_selection = (
            json.loads(json.dumps(lane_selection_meta, allow_nan=False))
            if isinstance(lane_selection_meta, dict)
            else None
        )
        if store.compact and store._codec is not None and store.fit_sha256 is None:
            try:
                store.fit_sha256 = fit_digest(store._codec)
            except RuntimeError:
                store.fit_sha256 = None
        if store.compact and load_vectors:
            store._codes = (
                compact_codes
                if compact_codes is not None
                else [None] * len(store._vectors)
            )
        else:
            store._codes = None
        store._dirty = True
        store.persist_index = bool(meta.get("persist_index", True))
        if index_meta.get("type"):
            store._index = store._make_index()
            store._index.persist_q8 = store.persist_q8
            store._index.load_state(
                index_meta, index_arrays, store._vectors, store._payloads
            )
            set_rows = getattr(store._index, "set_vector_rows", None)
            if set_rows is not None:
                set_rows(store._vectors)
            store._dirty = False
        if isinstance(store._index, FlatIndex):
            store._index._vectors = store._vectors
            store._index._payloads = store._payloads
            store._index._matrix = None
            store._index._norms = None
        store._replay_log(repair=repair_wal)
        return store
