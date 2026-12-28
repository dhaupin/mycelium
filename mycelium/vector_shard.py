"""Vector-aware shard routing and bounded fanout.

The key-hash ``ShardedDB`` routes by document key. This module adds a separate,
explicit vector partition: a deterministic k-means model assigns vectors to
shards, and a query probes only the shards whose centroids are nearest. It is
useful when shards are physically partitioned by vector space and the caller
accepts the recall of a bounded probe.

The module keeps key-hash ``ShardedDB`` storage unchanged. It provides the
routing spec, local ``VectorShardedDB``, portable MYCS4 shard export, and
``VectorShardedRemote`` for bounded range-read fanout.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

import numpy as np

from .filters import compile_where
from .fsutil import fsync_directory, sha256_file as _sha256_file
from .jsonutil import validate_payload
from .store.sharding import (
    _FANOUT_MIN_WORK,
    _check_bounds,
    _count_store,
    _load_shard_manifest,
    _run_shard_loads,
    _safe_file_name,
    _scan_stores,
    _store_matching_keys,
    flush_shard_generation,
    shard_lock_path,
)

SCHEMA = "mycelium-vector-shard@1"


def _reject_constant(value: str):
    raise ValueError(f"vector shard manifest has a non-finite number: {value}")


class VectorShardMatch(NamedTuple):
    key: str
    distance: float
    payload: object
    shard: int


@dataclass(frozen=True)
class VectorShardSpec:
    dim: int
    shards: int
    centroids: tuple
    metric: str = "l2"
    seed: int = 0
    spec: int = 1

    def __post_init__(self) -> None:
        if self.spec != 1:
            raise ValueError("unsupported vector shard spec version")
        if self.dim <= 0:
            raise ValueError("dim must be positive")
        if self.shards <= 0:
            raise ValueError("shards must be positive")
        if self.metric not in ("l2", "cosine"):
            raise ValueError("metric must be l2 or cosine")
        if len(self.centroids) != self.shards:
            raise ValueError("centroid count must match shards")
        for centroid in self.centroids:
            if len(centroid) != self.dim:
                raise ValueError("centroid dimension mismatch")
            if not np.all(np.isfinite(centroid)):
                raise ValueError("centroid has a non-finite value")

    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "spec": self.spec,
            "dim": self.dim,
            "shards": self.shards,
            "metric": self.metric,
            "seed": self.seed,
            "centroids": [[float(value) for value in row] for row in self.centroids],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "VectorShardSpec":
        if not isinstance(data, dict):
            raise ValueError("vector shard spec must be an object")
        if data.get("schema", SCHEMA) != SCHEMA:
            raise ValueError("unsupported vector shard schema")
        try:
            dim = data["dim"]
            shards = data["shards"]
            centroids = data["centroids"]
        except KeyError as error:
            raise ValueError(f"vector shard spec is missing {error.args[0]}") from None
        for name, value in (
            ("dim", dim),
            ("shards", shards),
            ("seed", data.get("seed", 0)),
            ("spec", data.get("spec", 1)),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"vector shard spec {name} must be an integer")
        if not isinstance(centroids, (list, tuple)):
            raise ValueError("vector shard centroids must be a list")
        rows = []
        for row in centroids:
            if not isinstance(row, (list, tuple)):
                raise ValueError("vector shard centroid must be a list")
            values = []
            for value in row:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("vector shard centroid has a non-numeric value")
                values.append(float(value))
            rows.append(tuple(values))
        metric = data.get("metric", "l2")
        if not isinstance(metric, str):
            raise ValueError("vector shard metric must be a string")
        return cls(
            dim=dim,
            shards=shards,
            centroids=tuple(rows),
            metric=metric,
            seed=data.get("seed", 0),
            spec=data.get("spec", 1),
        )

    def spec_hash(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def distances(self, vector) -> np.ndarray:
        query = _vector(vector, self.dim)
        centroids = np.asarray(self.centroids, dtype=float)
        if self.metric == "l2":
            return np.sum((centroids - query) ** 2, axis=1)
        query_norm = np.linalg.norm(query)
        norms = np.linalg.norm(centroids, axis=1)
        denominator = query_norm * norms
        dots = centroids @ query
        return np.where(denominator > 0, 1.0 - dots / denominator, 1.0)

    def shard_for(self, vector) -> int:
        return int(np.argmin(self.distances(vector)))

    def distances_batch(self, vectors, *, chunk_size: int = 4096) -> np.ndarray:
        """Compute distances for many vectors in bounded memory chunks."""
        data = np.asarray(vectors, dtype=float)
        if data.ndim != 2 or data.shape[1] != self.dim:
            raise ValueError(f"vectors must have shape (n, {self.dim})")
        if data.size and not np.all(np.isfinite(data)):
            raise ValueError("vectors contain a non-finite value")
        centroids = np.asarray(self.centroids, dtype=float)
        chunks = []
        if self.metric == "l2":
            for start in range(0, len(data), chunk_size):
                block = data[start : start + chunk_size]
                chunks.append(
                    np.sum((block[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
                )
        else:
            centroid_norms = np.linalg.norm(centroids, axis=1)
            for start in range(0, len(data), chunk_size):
                block = data[start : start + chunk_size]
                query_norms = np.linalg.norm(block, axis=1)
                denominator = query_norms[:, None] * centroid_norms[None, :]
                dots = block @ centroids.T
                chunks.append(
                    np.where(denominator > 0, 1.0 - dots / denominator, 1.0)
                )
        if not chunks:
            return np.empty((0, self.shards), dtype=float)
        return chunks[0] if len(chunks) == 1 else np.vstack(chunks)

    def shard_for_batch(self, vectors) -> np.ndarray:
        data = np.asarray(vectors, dtype=float)
        if len(data) == 0:
            return np.empty(0, dtype=np.intp)
        return np.argmin(self.distances_batch(data), axis=1)

    def _route_count(self, nprobe: int | None) -> int:
        if nprobe is not None and (
            isinstance(nprobe, bool) or not isinstance(nprobe, int)
        ):
            raise ValueError("nprobe must be an integer or None")
        count = self.shards if nprobe is None else nprobe
        if count < 1 or count > self.shards:
            raise ValueError(f"nprobe must be between 1 and {self.shards}")
        return count

    def route(self, vector, nprobe: int | None = None) -> list[int]:
        count = self._route_count(nprobe)
        order = np.argsort(self.distances(vector), kind="stable")
        return [int(index) for index in order[:count]]

    def route_batch(
        self, vectors, nprobe: int | None = None
    ) -> list[list[int]]:
        """Route many queries with one batched centroid-distance pass."""
        count = self._route_count(nprobe)
        queries = list(vectors)
        if not queries:
            return []
        order = np.argsort(
            self.distances_batch(np.asarray(queries, dtype=float)),
            axis=1,
            kind="stable",
        )
        return [[int(index) for index in row[:count]] for row in order]


def _nearest_distances(data: np.ndarray, centers: np.ndarray, *, chunk_size: int = 8192):
    """Return per-row nearest center index and exact squared distance in chunks.

    The dot-product ranking is guarded by a floating-point error bound. Rows
    whose best and second-best scores are within the bound are reranked with
    the exact subtraction formula, so large offsets and near ties keep the
    same labels and distances as the direct scan.
    """
    data = np.asarray(data, dtype=float)
    centers = np.asarray(centers, dtype=float)
    labels = np.empty(len(data), dtype=np.intp)
    nearest = np.empty(len(data), dtype=float)
    if not len(data):
        return labels, nearest
    center_norms = np.einsum("ij,ij->i", centers, centers)
    data_norms = np.einsum("ij,ij->i", data, data)
    max_center_radius = float(np.sqrt(np.max(np.maximum(center_norms, 0.0))))
    eps = float(np.finfo(float).eps)
    dim = data.shape[1]
    for start in range(0, len(data), chunk_size):
        stop = min(start + chunk_size, len(data))
        block = data[start:stop]
        distances = (
            data_norms[start:stop, None]
            + center_norms[None, :]
            - 2.0 * (block @ centers.T)
        )
        indices = np.argmin(distances, axis=1)
        if len(centers) > 1:
            rows = np.arange(stop - start)
            best = distances[rows, indices]
            second = np.partition(distances, 1, axis=1)[:, 1]
            radius = (
                np.sqrt(np.maximum(data_norms[start:stop], 0.0))
                + max_center_radius
            )
            bound = 16.0 * (dim + 2) * eps * radius * radius
            ambiguous = ((second - best) <= 2.0 * bound) | ~np.isfinite(
                distances
            ).all(axis=1)
            if np.any(ambiguous):
                exact = np.sum(
                    (block[ambiguous, None, :] - centers[None, :, :]) ** 2,
                    axis=2,
                )
                indices[ambiguous] = np.argmin(exact, axis=1)
        labels[start:stop] = indices
        nearest[start:stop] = np.sum((block - centers[indices]) ** 2, axis=1)
    return labels, nearest


def _squared_distances_to_center(
    data: np.ndarray, center: np.ndarray, *, chunk_size: int = 8192
) -> np.ndarray:
    distances = np.empty(len(data), dtype=float)
    for start in range(0, len(data), chunk_size):
        stop = min(start + chunk_size, len(data))
        distances[start:stop] = np.sum(
            (data[start:stop] - center) ** 2, axis=1
        )
    return distances


def train_vector_shards(
    vectors,
    shards: int,
    *,
    dim: int | None = None,
    metric: str = "l2",
    seed: int = 0,
    iterations: int = 25,
) -> VectorShardSpec:
    """Fit deterministic k-means centroids and return a routing spec."""
    data = np.asarray(vectors, dtype=float)
    if data.ndim != 2:
        raise ValueError("vectors must be a 2D array")
    if dim is not None and data.shape[1] != int(dim):
        raise ValueError(f"vector dimension is {data.shape[1]}, not {dim}")
    if shards < 1 or shards > len(data):
        raise ValueError("shards must be between 1 and the number of vectors")
    if metric not in ("l2", "cosine"):
        raise ValueError("metric must be l2 or cosine")
    if iterations < 1:
        raise ValueError("iterations must be positive")
    rng = np.random.default_rng(seed)
    first = data[int(rng.integers(len(data)))]
    centroids = [first]
    nearest = _squared_distances_to_center(data, first)
    for _ in range(1, shards):
        total = float(np.sum(nearest))
        probabilities = (
            np.full(len(data), 1.0 / len(data))
            if total == 0
            else nearest / total
        )
        chosen = data[int(rng.choice(len(data), p=probabilities))]
        centroids.append(chosen)
        if len(centroids) < shards:
            nearest = np.minimum(
                nearest, _squared_distances_to_center(data, chosen)
            )
    centroids = np.asarray(centroids, dtype=float)
    for _ in range(iterations):
        labels, _ = _nearest_distances(data, centroids)
        updated = centroids.copy()
        for index in range(shards):
            members = data[labels == index]
            if len(members):
                updated[index] = members.mean(axis=0)
            else:
                _, distances = _nearest_distances(data, updated)
                farthest = int(np.argmax(distances))
                updated[index] = data[farthest]
        if np.allclose(updated, centroids, atol=1e-12):
            centroids = updated
            break
        centroids = updated
    return VectorShardSpec(
        dim=int(data.shape[1]),
        shards=int(shards),
        centroids=tuple(tuple(float(value) for value in row) for row in centroids),
        metric=metric,
        seed=int(seed),
    )


def _partition_chunk(spec: VectorShardSpec, groups: list[list], chunk: list) -> None:
    vectors = np.asarray([vector for _, vector, _ in chunk], dtype=float)
    numbers = spec.shard_for_batch(vectors)
    for record, number in zip(chunk, numbers):
        groups[int(number)].append(record)


def partition_records(spec: VectorShardSpec, records) -> list[list]:
    """Group ``(key, vector, payload)`` records by their nearest shard.

    Vectors are routed in bounded chunks with one batched distance pass per
    chunk, so large record streams do not route one row at a time.
    """
    groups = [[] for _ in range(spec.shards)]
    chunk = []
    for record in records:
        key, vector, payload = record
        _vector(vector, spec.dim)
        chunk.append((key, vector, payload))
        if len(chunk) >= 8192:
            _partition_chunk(spec, groups, chunk)
            chunk = []
    if chunk:
        _partition_chunk(spec, groups, chunk)
    return groups


def _index_search_kwargs(index_nprobe, search_kwargs: dict) -> dict:
    if index_nprobe is None:
        return dict(search_kwargs)
    if (
        isinstance(index_nprobe, bool)
        or not isinstance(index_nprobe, int)
        or index_nprobe < 1
    ):
        raise ValueError("index_nprobe must be a positive integer")
    result = dict(search_kwargs)
    result["nprobe"] = index_nprobe
    return result


def search_vector_shards(
    spec: VectorShardSpec,
    shards,
    vector,
    k: int = 10,
    *,
    nprobe: int | None = None,
    index_nprobe: int | None = None,
    search_workers: int = 1,
    where=None,
    _executor: ThreadPoolExecutor | None = None,
    **search_kwargs,
) -> list[VectorShardMatch]:
    """Search only routed shards and merge their top-k results.

    ``nprobe`` controls routing between shards. ``index_nprobe`` controls the
    IVF probe count inside each routed shard; without it, the shard keeps the
    probe count it was built with. ``search_workers`` searches up to that many
    routed shards concurrently. ``where`` filters each routed shard before
    ranking. Results keep the ``(distance, key)`` order.
    """
    if len(shards) != spec.shards:
        raise ValueError("shard count does not match the spec")
    if isinstance(k, bool) or not isinstance(k, int) or k < 0:
        raise ValueError("k must be a non-negative integer")
    if k == 0:
        return []
    if (
        isinstance(search_workers, bool)
        or not isinstance(search_workers, int)
        or search_workers < 1
    ):
        raise ValueError("search_workers must be a positive integer")
    search_kwargs = _index_search_kwargs(index_nprobe, search_kwargs)
    predicate = compile_where(where)
    routed = spec.route(vector, nprobe)
    filtered = None
    if where is not None:
        filtered = {}
        for number in routed:
            keys = _store_matching_keys(shards[number], where, predicate)
            if keys:
                filtered[number] = keys
    matches = []

    def shard_nearest(number: int):
        if filtered is None:
            return shards[number].nearest(vector, k=k, **search_kwargs)
        keys = filtered.get(number)
        if not keys:
            return []
        return shards[number].nearest(
            vector, k=k, keys=keys, **search_kwargs
        )

    work = sum(len(shards[number]) for number in routed) * spec.dim
    if search_workers <= 1 or len(routed) <= 1 or work < _FANOUT_MIN_WORK:
        for number in routed:
            for match in shard_nearest(number):
                matches.append(
                    VectorShardMatch(match.key, match.distance, match.payload, number)
                )
    else:
        pool = _executor
        owned = pool is None
        if owned:
            pool = ThreadPoolExecutor(
                max_workers=min(search_workers, len(routed))
            )
        try:
            futures = {
                number: pool.submit(shard_nearest, number)
                for number in routed
            }
            for number, future in futures.items():
                for match in future.result():
                    matches.append(
                        VectorShardMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )
        finally:
            if owned:
                pool.shutdown(wait=True)
    matches.sort(key=lambda match: (match.distance, match.key))
    return matches[:k]


def _vector(vector, dim: int) -> np.ndarray:
    array = np.asarray(vector, dtype=float)
    if array.shape != (dim,):
        raise ValueError(f"vector must have dimension {dim}")
    if not np.all(np.isfinite(array)):
        raise ValueError("vector contains a non-finite value")
    return array


VECTOR_DB_SCHEMA = "mycelium-vector-shard-db@1"
VECTOR_PORTABLE_SCHEMA = "mycelium-vector-shard-portable@1"


class VectorShardedDB:
    """A local database whose shards are partitioned by vector space.

    A key is placed in the shard of its nearest centroid. The key directory is
    rebuilt from shard contents on open and checked against the spec, so a
    misplaced key fails closed. Search routes a query to ``nprobe`` shards; the
    default probes every shard. ``index_nprobe`` sets the per-shard IVF probe
    count without changing routing. ``search_workers`` searches routed shards
    concurrently and keeps the ``(distance, key)`` merge order. ``search_batch``
    keeps that shape for a query list and can route all queries in one batch
    and send each shard's query group to ``nearest_batch`` once. A read-only
    handle can pass ``load_vectors=False`` for graph shards; search uses the
    persisted graph index and ``get`` fails until reopened with vectors. One
    root lock sidecar allows one writer or several readers at a time.
    """

    def __init__(
        self,
        root,
        spec: VectorShardSpec | None = None,
        *,
        dim: int | None = None,
        readonly: bool = False,
        index: str = "flat",
        search_workers: int = 1,
        load_vectors: bool = True,
        **options,
    ):
        from .store.kv import MyceliumKV
        from .store.locking import FileLock

        if (
            isinstance(search_workers, bool)
            or not isinstance(search_workers, int)
            or search_workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        if not load_vectors and not readonly:
            raise ValueError("load_vectors=False requires readonly=True")
        self.root = Path(root)
        self.readonly = readonly
        self.search_workers = search_workers
        self.load_vectors = load_vectors
        self._pools: dict[int, ThreadPoolExecutor] = {}
        self.manifest_path = self.root / "manifest.json"
        if readonly and not self.manifest_path.exists():
            raise FileNotFoundError(f"vector-sharded database does not exist: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(shard_lock_path(self.root)).acquire(shared=readonly)
        self._closed = False
        try:
            if self.manifest_path.exists():
                manifest, self.spec, self._storage, entries = _load_shard_manifest(
                    self.root,
                    schema=VECTOR_DB_SCHEMA,
                    spec_type=VectorShardSpec,
                    missing_message=(
                        f"vector-sharded database does not exist: {self.root}"
                    ),
                    label="vector shard",
                    schema_error="unsupported vector-sharded manifest schema",
                    dim=dim,
                    require_id=False,
                    allow_missing_storage=True,
                )
                self.shards = []
                self._shard_hashes: list[str | None] = []

                def load_shard(entry):
                    path = self.root / entry["file"]
                    digest = _sha256_file(path)
                    if digest != entry["sha256"]:
                        raise ValueError(f"vector shard checksum mismatch: {path}")
                    shard = MyceliumKV.load(
                        path,
                        load_vectors=load_vectors,
                        repair_wal=not readonly,
                    )
                    shard.auto_flush = False
                    if shard.dim != self.spec.dim:
                        raise ValueError(f"vector shard dimension mismatch: {path}")
                    if shard.index_name != self._storage.get("index", shard.index_name):
                        raise ValueError(f"vector shard index mismatch: {path}")
                    return shard, digest

                loaded = _run_shard_loads(
                    [
                        lambda entry=entry: load_shard(entry)
                        for entry in entries
                    ],
                    work_bytes=sum(
                        (self.root / entry["file"]).stat().st_size
                        for entry in entries
                    ),
                )
                for shard, digest in loaded:
                    self.shards.append(shard)
                    self._shard_hashes.append(digest)
                self._keys = {}
                for number, shard in enumerate(self.shards):
                    for key in shard.keys():
                        if key in self._keys:
                            raise ValueError(f"duplicate vector shard key: {key!r}")
                        # Compact snapshots store decoded vectors. A decoded vector
                        # can cross a routing boundary, so the recorded shard wins.
                        self._keys[key] = number
            else:
                if not load_vectors:
                    raise ValueError(
                        "load_vectors=False requires an existing vector-sharded database"
                    )
                if spec is None:
                    raise ValueError("spec is required when creating a vector-sharded database")
                self.spec = spec if isinstance(spec, VectorShardSpec) else VectorShardSpec.from_dict(spec)
                if dim is not None and dim != self.spec.dim:
                    raise ValueError(f"vector shard dimension is {self.spec.dim}, not {dim}")
                self._storage = {"index": index, **options}
                self._storage.pop("auto_flush", None)
                self.shards = [
                    MyceliumKV(
                        self.spec.dim,
                        path=self.root / f"shard-{number:03d}.myc",
                        auto_flush=False,
                        **self._storage,
                    )
                    for number in range(self.spec.shards)
                ]
                self._shard_hashes = [None] * self.spec.shards
                self._keys = {}
        except Exception:
            self._lock.release()
            raise

    @classmethod
    def create(
        cls,
        root,
        records,
        shards: int,
        *,
        dim: int | None = None,
        metric: str = "l2",
        seed: int = 0,
        iterations: int = 25,
        index: str = "flat",
        **options,
    ) -> "VectorShardedDB":
        root_path = Path(root)
        if (root_path / "manifest.json").exists():
            raise FileExistsError(f"vector-sharded database already exists: {root}")
        records = list(records)
        if not records:
            raise ValueError("records must not be empty")
        vectors = [record[1] for record in records]
        spec = train_vector_shards(
            vectors,
            shards,
            dim=dim,
            metric=metric,
            seed=seed,
            iterations=iterations,
        )
        existed = root_path.exists()
        before_names = (
            {entry.name for entry in root_path.iterdir()}
            if existed and root_path.is_dir()
            else set()
        )
        database = None
        try:
            database = cls(root_path, spec, index=index, **options)
            keys: list[str] = []
            vectors: list = []
            payloads: list = []
            for key, vector, payload in records:
                keys.append(key)
                vectors.append(vector)
                payloads.append(payload)
            database.put_many(keys, vectors, payloads)
            database.flush()
        except Exception:
            if database is not None:
                # Release without flushing: close() would write a manifest
                # and leave a half-created database behind.
                try:
                    database._shutdown_pools()
                except Exception:
                    pass
                lock = getattr(database, "_lock", None)
                database._closed = True
                database._lock = None
                if lock is not None:
                    try:
                        lock.release()
                    except Exception:
                        pass
            if not existed:
                shutil.rmtree(root_path, ignore_errors=True)
            elif root_path.is_dir():
                for entry in root_path.iterdir():
                    if entry.name in before_names:
                        continue
                    try:
                        if entry.is_dir() and not entry.is_symlink():
                            shutil.rmtree(entry, ignore_errors=True)
                        else:
                            entry.unlink(missing_ok=True)
                    except OSError:
                        pass
            raise
        return database

    @classmethod
    def open(cls, root, *, readonly: bool = False, **options) -> "VectorShardedDB":
        return cls(root, readonly=readonly, **options)

    @property
    def dim(self) -> int:
        return self.spec.dim

    def __len__(self) -> int:
        return len(self._keys)

    def __contains__(self, key: str) -> bool:
        return key in self._keys

    def keys(self) -> list[str]:
        return sorted(self._keys)

    def _check_writable(self) -> None:
        if self.readonly:
            raise PermissionError("vector-sharded database is read-only")
        if getattr(self, "_closed", False):
            raise RuntimeError("vector-sharded database is closed")

    def _pool_for(self, workers: int) -> ThreadPoolExecutor:
        size = min(workers, self.spec.shards)
        pool = self._pools.get(size)
        if pool is None:
            pool = ThreadPoolExecutor(
                max_workers=size, thread_name_prefix="mycelium-vshard"
            )
            self._pools[size] = pool
        return pool

    def _shutdown_pools(self) -> None:
        pools = getattr(self, "_pools", None)
        if not pools:
            return
        for pool in pools.values():
            pool.shutdown(wait=True)
        pools.clear()

    def put(self, key: str, vector, payload=None) -> "VectorShardedDB":
        self._check_writable()
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        vector = _vector(vector, self.dim)
        number = self.spec.shard_for(vector)
        previous = self._keys.get(key)
        # Write the new copy before removing the old one: a rejected payload
        # must leave the existing record untouched.
        self.shards[number].put(key, vector, payload)
        if previous is not None and previous != number:
            if key in self.shards[previous]:
                self.shards[previous].delete(key)
        self._keys[key] = number
        return self

    def put_many(self, keys, vectors, payloads=None) -> "VectorShardedDB":
        self._check_writable()
        key_list = list(keys)
        if len(key_list) != len(vectors):
            raise ValueError("keys must match the number of vectors")
        if payloads is None:
            payloads = [None] * len(key_list)
        if len(payloads) != len(key_list):
            raise ValueError("payloads must match the number of vectors")
        latest = {}
        for key, vector, payload in zip(key_list, vectors, payloads):
            if not isinstance(key, str):
                raise TypeError("keys must be strings")
            validate_payload(payload, f"payload for {key!r}")
            latest[key] = (_vector(vector, self.dim), payload)
        groups = [([], [], []) for _ in range(self.spec.shards)]
        entries = list(latest.items())
        if entries:
            matrix = np.asarray([vector for _, (vector, _) in entries])
            numbers = self.spec.shard_for_batch(matrix)
        else:
            numbers = []
        moved = []
        placements = []
        for (key, (vector, payload)), number in zip(entries, numbers):
            number = int(number)
            previous = self._keys.get(key)
            if previous is not None and previous != number:
                moved.append((previous, key))
            group_keys, group_vectors, group_payloads = groups[number]
            group_keys.append(key)
            group_vectors.append(vector)
            group_payloads.append(payload)
            placements.append((key, number))
        # Every payload and vector is validated above, and every old copy is
        # removed only after all new shard writes succeed.
        for number, (group_keys, group_vectors, group_payloads) in enumerate(groups):
            if not group_keys:
                continue
            self.shards[number].put_many(
                group_keys,
                group_vectors,
                group_payloads,
            )
        for previous, key in moved:
            if key in self.shards[previous]:
                self.shards[previous].delete(key)
        for key, number in placements:
            self._keys[key] = number
        return self

    def get(self, key: str):
        if key not in self._keys:
            raise KeyError(key)
        return self.shards[self._keys[key]].get(key)

    def delete(self, key: str) -> "VectorShardedDB":
        self._check_writable()
        if key not in self._keys:
            return self
        self.shards[self._keys.pop(key)].delete(key)
        return self

    def route(self, vector, nprobe: int | None = None) -> list[int]:
        return self.spec.route(vector, nprobe)

    def search(
        self,
        vector,
        k: int = 10,
        *,
        nprobe: int | None = None,
        index_nprobe: int | None = None,
        search_workers: int | None = None,
        where=None,
        **kwargs,
    ):
        """Search routed shards and merge their top-k results.

        ``nprobe`` and ``index_nprobe`` select routing and per-shard IVF probes.
        ``search_workers`` overrides the handle default for this call. ``where``
        prefilters routed shards before ranking.
        """
        workers = self.search_workers if search_workers is None else search_workers
        valid_workers = (
            not isinstance(workers, bool)
            and isinstance(workers, int)
            and workers >= 1
        )
        work = sum(len(shard) for shard in self.shards) * self.dim
        executor = (
            self._pool_for(workers)
            if (
                valid_workers
                and workers > 1
                and self.spec.shards > 1
                and work >= _FANOUT_MIN_WORK
            )
            else None
        )
        return search_vector_shards(
            self.spec,
            self.shards,
            vector,
            k=k,
            nprobe=nprobe,
            index_nprobe=index_nprobe,
            search_workers=workers,
            where=where,
            _executor=executor,
            **kwargs,
        )

    def search_batch(
        self,
        vectors,
        k: int = 10,
        *,
        nprobe: int | None = None,
        index_nprobe: int | None = None,
        search_workers: int | None = None,
        batch_queries: bool = False,
        where=None,
        **kwargs,
    ) -> list[list[VectorShardMatch]]:
        """Return one routed top-k list per query in input order.

        The default keeps the per-query ``search`` path. ``batch_queries=True``
        routes all queries with one distance pass and sends each routed shard's
        query group to ``nearest_batch`` once. ``where`` filters each routed
        shard once before ranking. Merge order and ties follow the single-query
        path.
        """
        query_list = list(vectors)
        if not query_list:
            return []
        if not isinstance(batch_queries, bool):
            raise ValueError("batch_queries must be a boolean")
        if isinstance(k, bool) or not isinstance(k, int) or k < 0:
            raise ValueError("k must be a non-negative integer")
        if batch_queries and len(self.shards) != self.spec.shards:
            raise ValueError("shard count does not match the spec")
        if k == 0:
            return [[] for _ in query_list]
        workers = self.search_workers if search_workers is None else search_workers
        if (
            isinstance(workers, bool)
            or not isinstance(workers, int)
            or workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        if not batch_queries:
            return [
                self.search(
                    query,
                    k=k,
                    nprobe=nprobe,
                    index_nprobe=index_nprobe,
                    search_workers=workers,
                    where=where,
                    **kwargs,
                )
                for query in query_list
            ]
        search_kwargs = _index_search_kwargs(index_nprobe, kwargs)
        predicate = compile_where(where)
        routed = self.spec.route_batch(query_list, nprobe=nprobe)
        by_shard: dict[int, list[int]] = {}
        for query_index, numbers in enumerate(routed):
            for number in numbers:
                by_shard.setdefault(number, []).append(query_index)
        filtered = None
        if where is not None:
            filtered = {}
            for number in by_shard:
                keys = _store_matching_keys(
                    self.shards[number], where, predicate
                )
                if keys:
                    filtered[number] = keys
        results: list[list[VectorShardMatch]] = [[] for _ in query_list]

        def collect(number: int, indices: list[int], rows) -> None:
            for query_index, matches in zip(indices, rows):
                results[query_index].extend(
                    VectorShardMatch(
                        match.key, match.distance, match.payload, number
                    )
                    for match in matches
                )

        def run(number: int, indices: list[int]):
            queries = [query_list[index] for index in indices]
            if filtered is None:
                return self.shards[number].nearest_batch(
                    queries, k=k, **search_kwargs
                )
            keys = filtered.get(number)
            if not keys:
                return [[] for _ in indices]
            return self.shards[number].nearest_batch_keys(
                queries, k=k, keys=keys, **search_kwargs
            )

        tasks = sorted(
            (number, indices)
            for number, indices in by_shard.items()
            if filtered is None or filtered.get(number)
        )
        work = sum(len(shard) for shard in self.shards) * self.dim
        if workers > 1 and len(tasks) > 1 and work >= _FANOUT_MIN_WORK:
            pool = self._pool_for(workers)
            futures = [
                (number, indices, pool.submit(run, number, indices))
                for number, indices in tasks
            ]
            for number, indices, future in futures:
                collect(number, indices, future.result())
        else:
            for number, indices in tasks:
                collect(number, indices, run(number, indices))
        for matches in results:
            matches.sort(key=lambda match: (match.distance, match.key))
            del matches[k:]
        return results

    def count(
        self,
        where=None,
        *,
        prefix=None,
        after=None,
        before=None,
        start=None,
        end=None,
    ) -> int:
        """Count records across vector shards within optional key bounds."""
        _check_bounds(prefix, after, before, start, end)
        predicate = compile_where(where)
        return sum(
            _count_store(
                shard,
                where,
                predicate,
                prefix=prefix,
                start=start,
                end=end,
                after=after,
                before=before,
            )
            for shard in self.shards
        )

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
        """Return one globally key-ordered page across all vector shards."""
        return _scan_stores(
            self.shards,
            prefix=prefix,
            where=where,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
        )

    def export_portable(
        self,
        output_dir,
        *,
        checksum: bool = True,
        fsync: bool = True,
        release_lane: bool = False,
        format: str = "mycs4",
    ) -> dict:
        """Write a vector-routed shard manifest plus one portable file per shard."""
        from .portable import export_snapshot

        output_format = str(format).lower()
        if output_format not in {"mycs3", "mycs4"}:
            raise ValueError("portable shard format must be mycs3 or mycs4")
        suffix = ".mycs4" if output_format == "mycs4" else ".mycs"
        output = Path(output_dir)
        if output.resolve() == self.root.resolve():
            raise ValueError("use a separate directory for a portable shard export")
        if not all(shard.compact for shard in self.shards):
            raise ValueError("portable shard export requires compact=True")
        output.mkdir(parents=True, exist_ok=True)
        if not self.readonly:
            self.flush()
        entries = []
        first = None
        for number, shard in enumerate(self.shards):
            target = output / f"shard-{number:03d}{suffix}"
            detail = export_snapshot(
                shard.path,
                target,
                checksum=checksum,
                fsync=fsync,
                release_lane=release_lane,
                format=output_format,
            )
            metadata = (
                detail["lane_visibility"],
                detail["lane"],
                detail["space"],
            )
            if first is None:
                first = metadata
            elif metadata != first:
                raise ValueError("portable shard lane or space mismatch")
            entries.append(
                {
                    "id": number,
                    "file": target.name,
                    "count": len(shard),
                    "sha256": _sha256_file(target),
                    "codec": shard.compact_codec,
                    "code_nbytes": detail["code_nbytes"],
                    "lane_id": (detail["lane"] or {}).get("lane_id"),
                    "spec_hash": (detail["lane"] or {}).get("spec_hash"),
                }
            )
        lane_visibility, lane, space = first or (None, None, None)
        manifest = {
            "schema": VECTOR_PORTABLE_SCHEMA,
            "version": 1,
            "spec": self.spec.to_dict(),
            "spec_hash": self.spec.spec_hash(),
            "dim": self.dim,
            "shard_count": self.spec.shards,
            "format": output_format,
            "lane_visibility": lane_visibility or "public",
            "lane": lane,
            "space": space,
            "storage": self._storage,
            "shards": entries,
        }
        temporary = output / "manifest.tmp"
        try:
            with open(temporary, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(manifest, indent=2) + "\n")
                handle.flush()
                if fsync:
                    os.fsync(handle.fileno())
            os.replace(temporary, output / "manifest.json")
        finally:
            temporary.unlink(missing_ok=True)
        if fsync:
            fsync_directory(output)
        return manifest

    def flush(self) -> Path:
        self._check_writable()

        def build_manifest(entries: list[dict]) -> dict:
            return {
                "schema": VECTOR_DB_SCHEMA,
                "spec": self.spec.to_dict(),
                "spec_hash": self.spec.spec_hash(),
                "storage": self._storage,
                "shards": entries,
            }

        flush_shard_generation(
            self.root,
            self.manifest_path,
            self.shards,
            self._shard_hashes,
            build_manifest,
        )
        return self.manifest_path

    def stats(self) -> dict:
        return {
            "dim": self.dim,
            "shards": self.spec.shards,
            "count": len(self),
            "spec_hash": self.spec.spec_hash(),
            "distribution": [len(shard) for shard in self.shards],
            "manifest": str(self.manifest_path),
        }

    def __enter__(self) -> "VectorShardedDB":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> Path:
        lock = getattr(self, "_lock", None)
        closed = getattr(self, "_closed", False)
        try:
            if closed or self.readonly:
                return self.manifest_path
            return self.flush()
        finally:
            self._closed = True
            self._shutdown_pools()
            if lock is not None:
                self._lock = None
                lock.release()


class VectorShardedRemote:
    """Read a vector-routed MYCS4 shard export with bounded range reads.

    Opening reads only each shard header and manifest. A query probes
    ``nprobe`` shards, reads each probed shard's code section once, decodes it,
    and fetches keys and payloads only for that shard's local top-k.
    """

    def __init__(self, root, manifest: dict, spec: VectorShardSpec, snapshots):
        self.root = Path(root)
        self.manifest = manifest
        self.spec = spec
        self.snapshots = snapshots
        self.last_search = None

    @classmethod
    def open(cls, directory, base_url: str | None = None) -> "VectorShardedRemote":
        from .portable4 import FileRangeSource
        from .remote import RemoteSnapshot

        root = Path(directory)
        manifest_path = root / "manifest.json"
        if manifest_path.is_symlink():
            raise ValueError(f"symlinked vector shard manifest: {manifest_path}")
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except FileNotFoundError as error:
            raise FileNotFoundError(f"vector shard manifest is missing: {root}") from error
        except (ValueError, RecursionError) as error:
            raise ValueError("corrupt vector shard manifest") from error
        if not isinstance(manifest, dict):
            raise ValueError("vector shard manifest must be an object")
        if manifest.get("schema") != VECTOR_PORTABLE_SCHEMA:
            raise ValueError("unsupported vector shard portable schema")
        version = manifest.get("version", 0)
        if isinstance(version, bool) or not isinstance(version, int) or version != 1:
            raise ValueError("unsupported vector shard portable version")
        if manifest.get("format") != "mycs4":
            raise ValueError("vector shard portable export must be MYCS4")
        try:
            spec = VectorShardSpec.from_dict(manifest["spec"])
            dim = manifest["dim"]
            shard_count = manifest["shard_count"]
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("corrupt vector shard manifest") from error
        if (
            isinstance(dim, bool)
            or not isinstance(dim, int)
            or isinstance(shard_count, bool)
            or not isinstance(shard_count, int)
        ):
            raise ValueError("corrupt vector shard manifest")
        if manifest.get("spec_hash") != spec.spec_hash():
            raise ValueError("vector shard spec hash mismatch")
        if dim != spec.dim:
            raise ValueError("vector shard dimension does not match spec")
        shards = manifest.get("shards")
        if not isinstance(shards, list) or shard_count != spec.shards or len(shards) != shard_count:
            raise ValueError("vector shard count does not match spec")
        seen = set()
        snapshots = []
        for number, entry in enumerate(shards):
            if not isinstance(entry, dict) or "file" not in entry:
                raise ValueError("corrupt vector shard entry")
            entry_id = entry.get("id", number)
            if (
                isinstance(entry_id, bool)
                or not isinstance(entry_id, int)
                or entry_id != number
            ):
                raise ValueError("vector shard ids must be contiguous")
            name = entry["file"]
            if not _safe_file_name(name):
                raise ValueError(f"unsafe vector shard file: {name!r}")
            if name in seen:
                raise ValueError(f"duplicate vector shard file: {name}")
            seen.add(name)
            entry_count = entry.get("count")
            if entry_count is not None and (
                isinstance(entry_count, bool)
                or not isinstance(entry_count, int)
                or entry_count < 0
            ):
                raise ValueError("corrupt vector shard entry")
            if base_url:
                snapshot = RemoteSnapshot.open(
                    f"{base_url.rstrip('/')}/{name}"
                )
            else:
                path = root / name
                if path.is_symlink():
                    raise ValueError(f"symlinked vector shard file: {path}")
                if not path.is_file():
                    raise ValueError(f"missing vector shard file: {path}")
                snapshot = RemoteSnapshot(FileRangeSource(path))
            if snapshot.dim != dim:
                raise ValueError(f"vector shard dimension mismatch: {name}")
            if entry_count is not None and entry_count != snapshot.count:
                raise ValueError(f"vector shard count mismatch: {name}")
            snapshots.append(snapshot)
        return cls(root, manifest, spec, snapshots)

    def __len__(self) -> int:
        return sum(snapshot.count for snapshot in self.snapshots)

    def route(self, vector, nprobe: int | None = None) -> list[int]:
        return self.spec.route(vector, nprobe)

    def search(self, vector, k: int = 10, *, nprobe: int | None = None):
        if isinstance(k, bool) or not isinstance(k, int) or k < 0:
            raise ValueError("k must be a non-negative integer")
        routed = self.spec.route(vector, nprobe)
        before_bytes = [
            self.snapshots[number].source.stats().bytes_read for number in routed
        ]
        before_requests = [
            self.snapshots[number].source.stats().requests for number in routed
        ]
        matches = []
        for number in routed:
            for key, distance, payload, index in self.snapshots[number].search(
                vector, k=k
            ):
                matches.append(VectorShardMatch(key, distance, payload, number))
        after_bytes = [
            self.snapshots[number].source.stats().bytes_read for number in routed
        ]
        after_requests = [
            self.snapshots[number].source.stats().requests for number in routed
        ]
        self.last_search = {
            "shards": routed,
            "bytes_read": sum(after - before for after, before in zip(after_bytes, before_bytes)),
            "requests": sum(
                after - before for after, before in zip(after_requests, before_requests)
            ),
        }
        matches.sort(key=lambda match: (match.distance, match.key))
        return matches[:k]

    def stats(self) -> dict:
        total_bytes = sum(snapshot.header.file_length for snapshot in self.snapshots)
        last = self.last_search or {}
        return {
            "schema": VECTOR_PORTABLE_SCHEMA,
            "dim": self.dim,
            "shards": self.spec.shards,
            "count": len(self),
            "total_bytes": total_bytes,
            "format": self.manifest.get("format"),
            "lane": self.manifest.get("lane"),
            "space": self.manifest.get("space"),
            "last_search": dict(last),
            "bytes_fraction": round(
                float(last.get("bytes_read", 0)) / max(total_bytes, 1), 6
            ),
        }

    @property
    def dim(self) -> int:
        return self.spec.dim

    def clear_cache(self) -> None:
        """Forget decoded shard data so the next query pays the range read."""
        for snapshot in self.snapshots:
            snapshot.clear_cache()

    def close(self) -> None:
        return None
