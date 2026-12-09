"""Storage succession primitives: generations, migration, and invariants.

A generation is data, not a code path. The same logical corpus must survive a
codec change, a shard-count change, a portable export, rollback, and later
mutations without losing keys or payloads. Compact generations are lossy by
design, so the proof records reconstruction error and search recall instead of
claiming byte equality.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

import numpy as np

from mycelium.db import MyceliumDB
from mycelium.store.kv import SNAPSHOT_VERSION
from mycelium.store.sharding import ShardedDB


@dataclass(frozen=True)
class Generation:
    """A storage shape that can be written, read, and compared."""

    name: str
    format_version: int = 1
    compact: bool = False
    codec: str = "packed-residual-e8"
    base_bits: int = 6
    residual_bits: int = 5
    shards: int = 0
    index: str = "flat"

    def options(self) -> dict:
        options = {"index": self.index, "compact": self.compact}
        if self.compact:
            options.update(
                compact_codec=self.codec,
                compact_bits=self.base_bits,
                residual_bits=self.residual_bits,
            )
        return options

    def changes(self, other: "Generation") -> tuple[str, ...]:
        fields = (
            "format_version",
            "compact",
            "codec",
            "base_bits",
            "residual_bits",
            "shards",
            "index",
        )
        return tuple(name for name in fields if getattr(self, name) != getattr(other, name))


@dataclass(frozen=True)
class Evidence:
    """Measured result of reading one generation."""

    generation: Generation
    count: int
    keys_sha256: str
    payloads_sha256: str
    vectors_sha256: str
    vector_mse: float
    max_abs_error: float
    recall_at_k: float
    bytes: int

    def as_dict(self) -> dict:
        return {
            "generation": self.generation.name,
            "count": self.count,
            "keys_sha256": self.keys_sha256,
            "payloads_sha256": self.payloads_sha256,
            "vectors_sha256": self.vectors_sha256,
            "vector_mse": round(self.vector_mse, 8),
            "max_abs_error": round(self.max_abs_error, 8),
            "recall_at_k": round(self.recall_at_k, 6),
            "bytes": self.bytes,
            "bytes_per_vector": round(self.bytes / self.count, 3) if self.count else 0.0,
        }


@dataclass(frozen=True)
class SuccessionPolicy:
    """A conservative filter for choosing a successor.

    Fewest changed fields wins first, then reconstruction loss, then bytes.
    This is the "least volatile" rule: do not change a second knob to save a
    few bytes when a one-knob successor already clears the loss budget.
    """

    max_mse: float = 1.0
    min_recall: float = 0.9
    max_changes: int = 3


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def corpus_fingerprint(keys: list[str], vectors, payloads) -> dict:
    array = np.asarray(vectors, dtype=np.float32)
    if array.ndim != 2:
        raise ValueError("vectors must be an (N, dim) array")
    if len(keys) != len(array) or len(payloads) != len(array):
        raise ValueError("keys, vectors, and payloads must have the same length")
    ordered = sorted(zip(keys, range(len(keys))))
    sorted_keys = [key for key, _ in ordered]
    sorted_payloads = [payloads[index] for _, index in ordered]
    sorted_vectors = array[[index for _, index in ordered]]
    return {
        "count": len(keys),
        "dim": int(array.shape[1]),
        "keys_sha256": _sha256(canonical_json(sorted_keys).encode()),
        "payloads_sha256": _sha256(canonical_json(sorted_payloads).encode()),
        "vectors_sha256": _sha256(sorted_vectors.tobytes()),
    }


def _unique_keys(keys) -> list[str]:
    key_list = list(keys)
    if len(key_list) != len(set(key_list)):
        raise ValueError("a generation key set cannot contain duplicates")
    return key_list


def _check_declared(
    generation: Generation,
    *,
    compact: bool,
    codec: str,
    base_bits: int,
    residual_bits: int,
    index: str,
    shards: int,
) -> None:
    """Reject a declaration that does not match the data on disk."""
    if generation.format_version != SNAPSHOT_VERSION:
        raise ValueError(
            f"unsupported generation format version: {generation.format_version}"
        )
    if generation.compact != compact:
        raise ValueError(
            f"generation declares compact={generation.compact}, store has {compact}"
        )
    if generation.index != index:
        raise ValueError(f"generation declares index={generation.index}, store has {index}")
    if generation.shards != shards:
        raise ValueError(
            f"generation declares {generation.shards} shards, store has {shards}"
        )
    if compact and (
        generation.codec != codec
        or generation.base_bits != base_bits
        or generation.residual_bits != residual_bits
    ):
        raise ValueError(
            "generation codec declaration does not match the stored codec: "
            f"{generation.codec}/{generation.base_bits}+{generation.residual_bits} "
            f"vs {codec}/{base_bits}+{residual_bits}"
        )


def _file_bytes(path: Path, shards: int) -> int:
    if shards:
        return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())
    return path.stat().st_size


def write_generation(path, generation: Generation, keys, vectors, payloads) -> Path:
    target = Path(path)
    if target.exists():
        raise FileExistsError(f"generation target exists: {target}")
    if generation.format_version != SNAPSHOT_VERSION:
        raise ValueError(
            f"unsupported generation format version: {generation.format_version}"
        )
    key_list = _unique_keys(keys)
    array = np.asarray(vectors, dtype=np.float32)
    if array.ndim != 2:
        raise ValueError("vectors must be an (N, dim) array")
    if len(key_list) != len(array) or len(payloads) != len(array):
        raise ValueError("keys, vectors, and payloads must have the same length")
    if generation.shards:
        store = ShardedDB(
            target,
            dim=int(array.shape[1]),
            shards=generation.shards,
            **generation.options(),
        )
        try:
            store.put_many(key_list, array, payloads)
            store.flush()
        finally:
            store.close()
    else:
        with MyceliumDB.open(
            target,
            dim=int(array.shape[1]),
            auto_flush=False,
            **generation.options(),
        ) as db:
            db.put_many(key_list, array, payloads)
    return target


def _declaration(store, *, sharded: bool) -> dict:
    if sharded:
        storage = store.storage
        return {
            "compact": bool(storage.get("compact", False)),
            "codec": storage.get("compact_codec", "packed-residual-e8"),
            "base_bits": int(storage.get("compact_bits", 6)),
            "residual_bits": int(storage.get("residual_bits", 5)),
            "index": storage.get("index", "flat"),
            "shards": store.spec.shards,
        }
    return {
        "compact": store.compact,
        "codec": store.compact_codec,
        "base_bits": store.compact_bits,
        "residual_bits": store.residual_bits,
        "index": store.index_name,
        "shards": 0,
    }


def read_generation(path, generation: Generation, dim: int) -> dict[str, tuple]:
    target = Path(path)
    if generation.shards:
        store = ShardedDB(
            target,
            dim=dim,
            shards=generation.shards,
            readonly=True,
        )
        try:
            _check_declared(generation, **_declaration(store, sharded=True))
            return {key: store.get(key) for key in store.keys()}
        finally:
            store.close()
    with MyceliumDB.open(target, dim=dim, readonly=True) as db:
        _check_declared(generation, **_declaration(db.store, sharded=False))
        return {key: db.get(key) for key in db.keys()}


def describe_generation(path, generation: Generation, dim: int) -> dict:
    """Read the actual metadata instead of trusting the caller's label."""
    target = Path(path)
    if generation.shards:
        store = ShardedDB(target, dim=dim, shards=generation.shards, readonly=True)
        try:
            manifest = json.loads(store.manifest_path.read_text(encoding="utf-8"))
            return {
                "format_version": int(manifest.get("version", 1)),
                "compact": bool(store._storage.get("compact", False)),
                "codec": store._storage.get("compact_codec"),
                "base_bits": store._storage.get("compact_bits"),
                "residual_bits": store._storage.get("residual_bits"),
                "shards": store.spec.shards,
                "index": store._storage.get("index", "flat"),
            }
        finally:
            store.close()
    with MyceliumDB.open(target, dim=dim, readonly=True) as db:
        store = db.store
        return {
            "format_version": SNAPSHOT_VERSION,
            "compact": bool(store.compact),
            "codec": store.compact_codec if store.compact else None,
            "base_bits": store.compact_bits if store.compact else None,
            "residual_bits": store.residual_bits if store.compact else None,
            "shards": 0,
            "index": store.index_name,
        }


def _expected_metadata(generation: Generation) -> dict:
    expected = {
        "format_version": generation.format_version,
        "compact": generation.compact,
        "shards": generation.shards,
        "index": generation.index,
    }
    if generation.compact:
        expected.update(
            codec=generation.codec,
            base_bits=generation.base_bits,
            residual_bits=generation.residual_bits,
        )
    return expected


def _recall(target: dict[str, tuple], vectors, keys, queries, k: int) -> float:
    if not len(queries) or not target:
        return 1.0
    array = np.asarray(vectors, dtype=float)
    key_array = list(keys)
    if not key_array:
        return 1.0
    k = min(k, len(key_array))
    found = 0.0
    total = 0
    for query in np.asarray(queries, dtype=float):
        distances = np.sum((array - query) ** 2, axis=1)
        order = np.argsort(distances, kind="stable")
        threshold = distances[order[k - 1]]
        expected = {
            key for key, distance in zip(key_array, distances) if distance <= threshold
        }
        scored = sorted(
            (
                (float(np.sum((np.asarray(value[0], dtype=float) - query) ** 2)), key)
                for key, value in target.items()
            ),
            key=lambda item: (item[0], item[1]),
        )
        actual = {key for _, key in scored[:k]}
        if expected:
            found += len(expected & actual) / min(k, len(expected))
            total += 1
    return found / total if total else 1.0


def verify_generation(
    path,
    generation: Generation,
    keys,
    vectors,
    payloads,
    queries=None,
    k: int = 10,
) -> Evidence:
    key_list = _unique_keys(keys)
    array = np.asarray(vectors, dtype=np.float32)
    if array.ndim != 2:
        raise ValueError("vectors must be an (N, dim) array")
    if len(key_list) != len(array) or len(payloads) != len(array):
        raise ValueError("keys, vectors, and payloads must have the same length")
    actual = describe_generation(path, generation, int(array.shape[1]))
    expected_metadata = _expected_metadata(generation)
    for field, expected_value in expected_metadata.items():
        if actual.get(field) != expected_value:
            raise AssertionError(
                f"generation metadata mismatch for {field}: "
                f"{actual.get(field)!r} != {expected_value!r}"
            )
    target = read_generation(path, generation, int(array.shape[1]))
    expected = {key: index for index, key in enumerate(key_list)}
    if set(target) != set(expected):
        missing = sorted(set(expected) - set(target))
        extra = sorted(set(target) - set(expected))
        raise AssertionError(f"key mismatch: missing={missing[:5]} extra={extra[:5]}")
    decoded = np.asarray([target[key][0] for key in key_list], dtype=float).reshape(
        len(key_list), array.shape[1]
    )
    target_payloads = [target[key][1] for key in key_list]
    if target_payloads != list(payloads):
        raise AssertionError("payloads changed across the generation")
    errors = decoded - array
    if len(key_list):
        mse = float(np.mean(np.sum(errors**2, axis=1)))
        max_abs = float(np.max(np.abs(errors)))
    else:
        mse = 0.0
        max_abs = 0.0
    recall = _recall(target, array, key_list, array[:8] if queries is None else queries, k)
    fingerprint = corpus_fingerprint(key_list, decoded, target_payloads)
    return Evidence(
        generation=generation,
        count=len(target),
        keys_sha256=fingerprint["keys_sha256"],
        payloads_sha256=fingerprint["payloads_sha256"],
        vectors_sha256=fingerprint["vectors_sha256"],
        vector_mse=mse,
        max_abs_error=max_abs,
        recall_at_k=recall,
        bytes=_file_bytes(Path(path), generation.shards),
    )


def migrate(
    source_path,
    source_generation: Generation,
    target_path,
    target_generation: Generation,
    dim: int,
) -> Path:
    items = read_generation(source_path, source_generation, dim)
    keys = sorted(items)
    vectors = np.asarray([items[key][0] for key in keys], dtype=np.float32).reshape(
        len(keys), dim
    )
    payloads = [items[key][1] for key in keys]
    return write_generation(target_path, target_generation, keys, vectors, payloads)


def choose_least_volatile(
    current: Generation,
    candidates: Iterable[Generation],
    evidence: dict[str, Evidence],
    policy: SuccessionPolicy = SuccessionPolicy(),
) -> Generation:
    eligible = []
    for candidate in candidates:
        result = evidence.get(candidate.name)
        if result is None:
            continue
        changes = len(current.changes(candidate))
        if changes > policy.max_changes:
            continue
        if result.vector_mse > policy.max_mse:
            continue
        if result.recall_at_k < policy.min_recall:
            continue
        eligible.append((changes, result.vector_mse, result.bytes, candidate.name, candidate))
    if not eligible:
        raise ValueError("no candidate satisfies the succession policy")
    return min(eligible)[-1]


def export_portable(path, generation: Generation, output, dim: int) -> dict:
    target = Path(path)
    if generation.shards:
        store = ShardedDB(target, dim=dim, shards=generation.shards, readonly=True)
        try:
            _check_declared(generation, **_declaration(store, sharded=True))
            return store.export_portable(output)
        finally:
            store.close()
    with MyceliumDB.open(target, dim=dim, readonly=True) as db:
        _check_declared(generation, **_declaration(db.store, sharded=False))
        return db.export_portable(output)


def verify_portable(
    path,
    keys,
    vectors,
    payloads,
    queries=None,
    k: int = 10,
    generation: Generation | None = None,
    label: str | None = None,
) -> Evidence:
    key_list = _unique_keys(keys)
    array = np.asarray(vectors, dtype=np.float32)
    if array.ndim != 2:
        raise ValueError("vectors must be an (N, dim) array")
    if len(key_list) != len(array) or len(payloads) != len(array):
        raise ValueError("keys, vectors, and payloads must have the same length")
    with MyceliumDB.open_portable(path) as db:
        if generation is not None:
            store = db.store
            expected = _expected_metadata(generation)
            actual = {
                "compact": bool(store.compact),
                "codec": store.compact_codec,
                "base_bits": store.compact_bits,
                "residual_bits": store.residual_bits,
            }
            for field, expected_value in expected.items():
                if field in actual and actual[field] != expected_value:
                    raise AssertionError(
                        f"portable metadata mismatch for {field}: "
                        f"{actual[field]!r} != {expected_value!r}"
                    )
        target = {key: db.get(key) for key in db.keys()}
    expected = {key: index for index, key in enumerate(key_list)}
    if set(target) != set(expected):
        raise AssertionError("portable key set changed")
    decoded = np.asarray([target[key][0] for key in key_list], dtype=float).reshape(
        len(key_list), array.shape[1]
    )
    if [target[key][1] for key in key_list] != list(payloads):
        raise AssertionError("portable payloads changed")
    errors = decoded - array
    if len(key_list):
        mse = float(np.mean(np.sum(errors**2, axis=1)))
        max_abs = float(np.max(np.abs(errors)))
    else:
        mse = 0.0
        max_abs = 0.0
    fingerprint = corpus_fingerprint(key_list, decoded, payloads)
    return Evidence(
        generation=(
            replace(generation, name=label)
            if generation is not None and label
            else generation or Generation("portable-e8", compact=True)
        ),
        count=len(target),
        keys_sha256=fingerprint["keys_sha256"],
        payloads_sha256=fingerprint["payloads_sha256"],
        vectors_sha256=fingerprint["vectors_sha256"],
        vector_mse=mse,
        max_abs_error=max_abs,
        recall_at_k=_recall(target, array, key_list, array[:8] if queries is None else queries, k),
        bytes=Path(path).stat().st_size,
    )
