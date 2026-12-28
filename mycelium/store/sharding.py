"""Small, local, shard-aware database contract.

Shards are assigned by a stable hash of the document key. This is storage
routing, not vector-space partitioning (IVF cells remain a search concern).
Each shard is a normal ``MyceliumKV`` snapshot; the directory adds a checksummed
manifest and a global top-k fanout.

Outside this shard layer: network shards, shard replication, cross-shard
transactions, online rebalancing, and consistency protocols.
"""

from __future__ import annotations

import copy
import hashlib
import heapq
import json
import os
import time
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from ..filters import compile_where
from ..fsutil import fsync_directory, sha256_file
from .kv import INDEX_KWARG_NAMES, MyceliumKV
from .lane_scope import normalize_visibility
from .locking import FileLock
from .receipt import RESIDUAL_CODECS, lane_block

MANIFEST_SCHEMA = "mycelium-shard-manifest@1"
PORTABLE_MANIFEST_SCHEMA = "mycelium-shard-portable@1"
SHARD_SCHEMA = "mycelium-shard@1"
# Fanout thread startup costs more than a shard scan below this many values.
_FANOUT_MIN_WORK = 2_000_000


def _reject_constant(value: str):
    raise ValueError(f"shard manifest has a non-finite number: {value}")


def _run_shard_loads(tasks, *, work_bytes=None):
    """Run independent shard loads on a small thread pool, in input order."""
    tasks = list(tasks)
    if len(tasks) <= 1:
        return [task() for task in tasks]
    if work_bytes is not None and work_bytes < 1 << 20:
        return [task() for task in tasks]
    workers = min(len(tasks), os.cpu_count() or 1, 8)
    if workers <= 1:
        return [task() for task in tasks]
    with ThreadPoolExecutor(
        max_workers=workers, thread_name_prefix="mycelium-shard-load"
    ) as executor:
        futures = [executor.submit(task) for task in tasks]
        return [future.result() for future in futures]


def _safe_file_name(name) -> bool:
    return (
        isinstance(name, str)
        and bool(name)
        and name not in (".", "..")
        and Path(name).name == name
    )


def shard_lock_path(root: Path) -> Path:
    """One writer/reader lock sidecar for a sharded database directory."""
    return Path(f"{root}.lock")


def _write_manifest_atomic(path: Path, manifest: dict) -> None:
    temporary = path.parent / (path.name + ".tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(manifest, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    fsync_directory(path.parent)


def flush_shard_generation(
    root: Path,
    manifest_path: Path,
    shards,
    hashes: list,
    build_manifest,
) -> None:
    """Commit changed shards and their manifest as one generation.

    Dirty shards are written to new generation files. The manifest replace is
    the commit point: the old shard files and WALs stay intact until it
    succeeds, so a crash or failure leaves the previous generation readable.
    """
    token = os.urandom(6).hex()
    saved = []
    obsolete = []
    entries = []
    try:
        for number, shard in enumerate(shards):
            old_path = shard.path
            old_log = shard.log_path
            saved.append((shard, old_path, old_log))
            dirty = (
                old_path is None
                or not old_path.is_file()
                or shard.is_dirty()
            )
            if dirty:
                if old_path is not None and old_path.is_file():
                    suffix = old_path.suffix or ".myc"
                    target = root / f"shard-{number:03d}.g{token}{suffix}"
                elif old_path is not None:
                    target = old_path
                else:
                    target = root / f"shard-{number:03d}.myc"
                shard.flush(target)
                digest = sha256_file(shard.path)
                hashes[number] = digest
                if (
                    old_path is not None
                    and old_path != shard.path
                    and old_path.is_file()
                ):
                    obsolete.append(old_path)
                    if old_log is not None:
                        obsolete.append(old_log)
            else:
                digest = hashes[number]
                if digest is None:
                    digest = sha256_file(old_path)
                    hashes[number] = digest
            entries.append(
                {
                    "id": number,
                    "file": shard.path.name,
                    "count": len(shard),
                    "sha256": digest,
                }
            )
        _write_manifest_atomic(manifest_path, build_manifest(entries))
    except Exception:
        for shard, old_path, old_log in saved:
            current = shard.path
            if current is not None and current != old_path:
                try:
                    current.unlink()
                except OSError:
                    pass
            current_log = shard.log_path
            if current_log is not None and current_log != old_log:
                try:
                    current_log.unlink()
                except OSError:
                    pass
            shard.path = old_path
            shard.log_path = old_log
            shard.mark_dirty()
        raise
    for path in obsolete:
        try:
            path.unlink()
        except OSError:
            pass
    if obsolete:
        fsync_directory(root)


def _read_shard_entries(
    root: Path,
    raw_shards,
    expected_shards: int,
    *,
    label: str = "shard",
    require_id: bool = True,
) -> list[dict]:
    """Validate shard manifest entries and their local files."""
    if not isinstance(raw_shards, list) or len(raw_shards) != expected_shards:
        raise ValueError(f"{label} manifest has the wrong shard list")
    entries: list[dict] = []
    seen_files: set[str] = set()
    for number, entry in enumerate(raw_shards):
        if (
            not isinstance(entry, dict)
            or not {"file", "sha256"} <= set(entry)
            or (require_id and "id" not in entry)
        ):
            raise ValueError(f"corrupt {label} manifest entry")
        entry_id = entry.get("id", number)
        if (
            isinstance(entry_id, bool)
            or not isinstance(entry_id, int)
            or entry_id != number
        ):
            raise ValueError(f"{label} ids must be contiguous and ordered")
        if not isinstance(entry["sha256"], str):
            raise ValueError(f"corrupt {label} manifest entry")
        if "count" in entry:
            count = entry["count"]
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError(f"corrupt {label} manifest entry")
        name = entry["file"]
        if not _safe_file_name(name):
            raise ValueError(f"unsafe {label} file: {name!r}")
        if name in seen_files:
            raise ValueError(f"duplicate {label} file: {name}")
        seen_files.add(name)
        path = root / name
        if path.is_symlink():
            raise ValueError(f"symlinked {label} file: {path}")
        if not path.is_file():
            raise ValueError(f"missing {label} file: {path}")
        entries.append(dict(entry))
    return entries


def _load_shard_manifest(
    root: Path,
    *,
    schema: str,
    spec_type,
    missing_message: str,
    label: str = "shard",
    schema_error: str | None = None,
    dim: int | None = None,
    shards: int | None = None,
    require_id: bool = True,
    allow_missing_storage: bool = False,
) -> tuple[dict, object, dict, list[dict]]:
    """Read a local shard manifest and validate its shard entries."""
    manifest_path = root / "manifest.json"
    if manifest_path.is_symlink():
        raise ValueError(f"symlinked {label} manifest: {manifest_path}")
    if not manifest_path.exists():
        raise FileNotFoundError(missing_message)
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"corrupt {label} manifest") from error
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("shards"), list
    ):
        raise ValueError(f"corrupt {label} manifest")
    if manifest.get("schema") != schema:
        raise ValueError(schema_error or f"unsupported {label} manifest schema")
    try:
        spec = spec_type.from_dict(manifest["spec"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"corrupt {label} manifest") from error
    if manifest.get("spec_hash") != spec.spec_hash():
        raise ValueError(f"{label} spec hash mismatch")
    if dim is not None and dim != spec.dim:
        raise ValueError(f"{label} dimension is {spec.dim}, not {dim}")
    if shards is not None and shards != spec.shards:
        raise ValueError(f"{label} count is {spec.shards}, not {shards}")
    storage = manifest.get("storage")
    if storage is None and allow_missing_storage:
        storage = {}
    if not isinstance(storage, dict):
        raise ValueError(f"corrupt {label} manifest storage")
    entries = _read_shard_entries(
        root,
        manifest["shards"],
        spec.shards,
        label=label,
        require_id=require_id,
    )
    return manifest, spec, dict(storage), entries


def _read_shard_manifest(
    root: Path, dim: int | None = None, shards: int | None = None
) -> tuple[dict, ShardSpec, dict, str, list[dict]]:
    """Read and structurally validate a standard shard manifest.

    Checksums are deliberately not read here: a bounded search handle verifies
    each shard when it loads it, so opening a 10M shard set does not touch
    every shard file.
    """
    manifest, spec, storage, entries = _load_shard_manifest(
        root,
        schema=MANIFEST_SCHEMA,
        spec_type=ShardSpec,
        missing_message=f"sharded database does not exist: {root}",
        label="shard",
        dim=dim,
        shards=shards,
    )
    visibility = normalize_visibility(storage.get("lane_visibility", "public"))
    return manifest, spec, storage, visibility, entries


def _check_loaded_shard(
    store: MyceliumKV, storage: dict, visibility: str, path: Path
) -> None:
    """The manifest must describe the codec each shard actually stores."""
    if store.compact != bool(storage.get("compact", False)):
        raise ValueError(f"shard storage does not match manifest: {path}")
    if store.index_name != storage.get("index", store.index_name):
        raise ValueError(f"shard index does not match manifest: {path}")
    if store.lane_visibility != visibility:
        raise ValueError(f"shard lane visibility does not match manifest: {path}")
    if store.compact:
        if store.compact_codec != storage.get(
            "compact_codec", store.compact_codec
        ):
            raise ValueError(f"shard codec does not match manifest: {path}")
        try:
            base_bits = int(storage.get("compact_bits", store.compact_bits))
        except (TypeError, ValueError):
            raise ValueError(
                f"shard base bits do not match manifest: {path}"
            ) from None
        if store.compact_bits != base_bits:
            raise ValueError(f"shard base bits do not match manifest: {path}")
        try:
            residual_bits = int(storage.get("residual_bits", store.residual_bits))
        except (TypeError, ValueError):
            raise ValueError(
                f"shard residual bits do not match manifest: {path}"
            ) from None
        if store.residual_bits != residual_bits:
            raise ValueError(f"shard residual bits do not match manifest: {path}")


@dataclass(frozen=True)
class ShardSpec:
    dim: int
    shards: int
    key_hash: str = "sha256"
    spec: int = 1

    def __post_init__(self) -> None:
        if self.spec != 1:
            raise ValueError("unsupported shard spec version")
        if self.dim <= 0:
            raise ValueError("dim must be positive")
        if self.shards <= 0:
            raise ValueError("shards must be positive")
        if self.key_hash != "sha256":
            raise ValueError("only sha256 shard routing is supported")

    def shard_for(self, key: str) -> int:
        if not isinstance(key, str):
            raise TypeError("keys must be strings")
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        return int.from_bytes(digest[:8], "big") % self.shards

    def to_dict(self) -> dict:
        return {
            "schema": SHARD_SCHEMA,
            "spec": self.spec,
            "dim": self.dim,
            "shards": self.shards,
            "key_hash": self.key_hash,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ShardSpec":
        return cls(
            dim=int(data["dim"]),
            shards=int(data["shards"]),
            key_hash=data.get("key_hash", "sha256"),
            spec=int(data.get("spec", 1)),
        )

    def spec_hash(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _prefix_upper(prefix: str) -> str | None:
    """Return the smallest string above every key that starts with ``prefix``."""
    chars = list(prefix)
    for index in range(len(chars) - 1, -1, -1):
        code = ord(chars[index])
        if code < 0x10FFFF:
            chars[index] = chr(code + 1)
            return "".join(chars[: index + 1])
    return None


def _scan_range(
    keys: list[str],
    *,
    prefix: str | None = None,
    start: str | None = None,
    end: str | None = None,
    after: str | None = None,
    before: str | None = None,
    reverse: bool = False,
) -> tuple[int, int]:
    """Return the half-open index range for key bounds on a sorted list."""
    lo = 0
    hi = len(keys)
    if prefix is not None:
        lo = max(lo, bisect_left(keys, prefix))
        upper = _prefix_upper(prefix)
        if upper is not None:
            hi = min(hi, bisect_left(keys, upper))
    if start is not None:
        lo = max(lo, bisect_left(keys, start))
    if end is not None:
        hi = min(hi, bisect_left(keys, end))
    if before is not None:
        hi = min(hi, bisect_left(keys, before))
    if after is not None:
        if reverse:
            hi = min(hi, bisect_left(keys, after))
        else:
            lo = max(lo, bisect_right(keys, after))
    return lo, max(lo, hi)


def _check_bounds(*values: str | None) -> None:
    for name, value in zip(("prefix", "after", "before", "start", "end"), values):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{name} must be a string or None")


def _ordered_store_keys(store) -> list[str]:
    ordered = getattr(store, "ordered_keys", None)
    if callable(ordered):
        return ordered()
    return sorted(store.keys())


def _store_matching_keys(store, where, predicate):
    """Return the keys matching ``where`` for one shard, or ``None``.

    Exact payload-index plans return their candidate set directly. Conservative
    plans apply the compiled predicate to every candidate, and a plan that needs
    a full scan applies it to every payload. This mirrors ``MyceliumDB`` so
    sharded handles keep identical filter semantics.
    """
    if predicate is None:
        return None
    candidates = None
    payload_candidates = getattr(store, "payload_candidates", None)
    if callable(payload_candidates):
        candidates = payload_candidates(where)
    if candidates is None:
        return [
            key for key, payload in store.iter_payloads() if predicate(payload)
        ]
    exact_candidates = getattr(store, "exact_payload_candidates", None)
    exact = exact_candidates(where) if callable(exact_candidates) else None
    if exact is not None:
        return list(exact)
    return [
        key
        for key in candidates
        if predicate(store.payload_for_key(key))
    ]


def _count_store(
    store,
    where=None,
    predicate=None,
    *,
    prefix: str | None = None,
    start: str | None = None,
    end: str | None = None,
    after: str | None = None,
    before: str | None = None,
) -> int:
    """Count one shard's records using its payload index and key order."""
    bounded = any(
        value is not None for value in (prefix, after, before, start, end)
    )
    if predicate is None:
        if not bounded:
            return len(store)
        keys = _ordered_store_keys(store)
        lo, hi = _scan_range(
            keys,
            prefix=prefix,
            start=start,
            end=end,
            after=after,
            before=before,
        )
        return hi - lo
    candidates = None
    payload_candidates = getattr(store, "payload_candidates", None)
    if callable(payload_candidates):
        candidates = payload_candidates(where)
    exact = None
    if candidates is not None:
        exact_candidates = getattr(store, "exact_payload_candidates", None)
        if callable(exact_candidates):
            exact = exact_candidates(where)
    if not bounded:
        if exact is not None:
            return len(exact)
        if candidates is not None:
            return sum(
                1
                for key in candidates
                if predicate(store.payload_for_key(key))
            )
        return sum(1 for _, payload in store.iter_payloads() if predicate(payload))
    ascending = _ordered_store_keys(store)
    lo, hi = _scan_range(
        ascending,
        prefix=prefix,
        start=start,
        end=end,
        after=after,
        before=before,
    )

    def in_range(key: str) -> bool:
        if prefix is not None and not key.startswith(prefix):
            return False
        if start is not None and key < start:
            return False
        if end is not None and key >= end:
            return False
        if after is not None and key <= after:
            return False
        if before is not None and key >= before:
            return False
        return True

    if exact is not None:
        if len(exact) * 4 < hi - lo:
            return sum(1 for key in exact if in_range(key))
        return sum(1 for index in range(lo, hi) if ascending[index] in exact)
    if candidates is not None:
        if len(candidates) * 4 < hi - lo:
            return sum(
                1
                for key in candidates
                if in_range(key)
                and predicate(store.payload_for_key(key))
            )
        return sum(
            1
            for index in range(lo, hi)
            if (key := ascending[index]) in candidates
            and predicate(store.payload_for_key(key))
        )
    return sum(
        1
        for index in range(lo, hi)
        if predicate(store.payload_for_key(ascending[index]))
    )


def _scan_stores(
    stores,
    *,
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
    """Merge one key-ordered scan page across several stores."""
    from ..db import ScanItem, ScanPage

    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("limit must be a positive integer")
    _check_bounds(prefix, after, before, start, end)
    if include_vectors and any(
        not getattr(store, "vectors_loaded", True) for store in stores
    ):
        raise ValueError(
            "include_vectors requires loaded vectors; reopen with load_vectors=True"
        )
    predicate = compile_where(where)
    iterables = []
    for store_index, store in enumerate(stores):
        if predicate is None:
            keys = _ordered_store_keys(store)
        else:
            matching = _store_matching_keys(store, where, predicate)
            keys = sorted(matching) if matching is not None else []
        lo, hi = _scan_range(
            keys,
            prefix=prefix,
            start=start,
            end=end,
            after=after,
            before=before,
            reverse=reverse,
        )
        segment = keys[lo:hi]
        if reverse:
            segment = list(reversed(segment))
        iterables.append([(key, store_index) for key in segment])
    merged = heapq.merge(*iterables, reverse=reverse)
    selected: list[tuple[str, int]] = []
    has_more = False
    for key, store_index in merged:
        if len(selected) >= limit:
            has_more = True
            break
        selected.append((key, store_index))
    items = []
    for key, store_index in selected:
        store = stores[store_index]
        payload = copy.deepcopy(store.payload_for_key(key))
        vector = store.vector_for_key(key) if include_vectors else None
        items.append(ScanItem(key=key, payload=payload, vector=vector))
    return ScanPage(
        items=items,
        next_after=items[-1].key if has_more and items else None,
        has_more=has_more,
    )


class ShardedMatch(NamedTuple):
    key: str
    distance: float
    payload: Any
    shard: int


class ShardedDB:
    """Local multi-shard database with deterministic key routing.

    With ``search_workers`` above 1, search fans out to all shards concurrently
    and keeps the global top-k order. A read-only handle can pass
    ``load_vectors=False`` for graph shards; search uses the persisted graph
    index and ``get`` fails until the handle is reopened with vectors.
    """

    def __init__(
        self,
        root,
        dim: int | None = None,
        shards: int | None = None,
        index: str = "flat",
        readonly: bool = False,
        search_workers: int = 1,
        load_vectors: bool = True,
        **options,
    ):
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
            raise FileNotFoundError(f"sharded database does not exist: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)
        self._lock = FileLock(shard_lock_path(self.root)).acquire(shared=readonly)
        self._closed = False
        try:
            if self.manifest_path.exists():
                manifest, spec, storage, visibility, entries = _read_shard_manifest(
                    self.root, dim=dim, shards=shards
                )
                self.spec = spec
                self.dim = spec.dim
                self._storage = dict(storage)
                self.lane_visibility = visibility
                self.shards: list[MyceliumKV] = []
                self._shard_hashes: list[str | None] = []

                def load_shard(number, entry):
                    path = self.root / entry["file"]
                    digest = sha256_file(path)
                    if digest != entry["sha256"]:
                        raise ValueError(f"shard checksum mismatch: {path}")
                    store = MyceliumKV.load(
                        path,
                        load_vectors=load_vectors,
                        repair_wal=not readonly,
                    )
                    store.auto_flush = False
                    if store.dim != self.dim:
                        raise ValueError(f"shard dimension mismatch: {path}")
                    self._check_storage(store, path)
                    misplaced = [
                        key
                        for key in store.keys()
                        if self.spec.shard_for(key) != number
                    ]
                    if misplaced:
                        raise ValueError(
                            f"shard {number} holds keys routed elsewhere: {misplaced[:3]}"
                        )
                    if "count" in entry and entry["count"] != store.snapshot_count:
                        raise ValueError(f"shard count mismatch: {path}")
                    return store, digest

                loaded = _run_shard_loads(
                    [
                        lambda number=number, entry=entry: load_shard(number, entry)
                        for number, entry in enumerate(entries)
                    ],
                    work_bytes=sum(
                        (self.root / entry["file"]).stat().st_size
                        for entry in entries
                    ),
                )
                for store, digest in loaded:
                    self.shards.append(store)
                    self._shard_hashes.append(digest)
            else:
                if not load_vectors:
                    raise ValueError(
                        "load_vectors=False requires an existing sharded database"
                    )
                if dim is None:
                    raise ValueError("dim is required when creating a sharded database")
                self.spec = ShardSpec(dim, 4 if shards is None else shards)
                self.dim = dim
                self._storage = {"index": index, **options}
                self._storage.pop("auto_flush", None)
                if "lane_visibility" in self._storage:
                    self._storage["lane_visibility"] = normalize_visibility(
                        self._storage["lane_visibility"]
                    )
                self.lane_visibility = self._storage.get("lane_visibility", "public")
                self.shards = [
                    MyceliumKV(
                        dim,
                        path=self.root / f"shard-{number:03d}.myc",
                        auto_flush=False,
                        **self._storage,
                    )
                    for number in range(self.spec.shards)
                ]
                self._shard_hashes = [None] * self.spec.shards
        except Exception:
            self._lock.release()
            self._closed = True
            raise

    @classmethod
    def load_portable(cls, directory) -> "ShardedDB":
        """Read a ``mycelium-shard-portable@1`` export without trusting it.

        This is the Python counterpart to the Node ``ShardedSnapshot`` reader.
        It verifies the manifest, every shard checksum, lane, count, dimension,
        and key routing before returning a read-only handle.
        """
        root = Path(directory)
        manifest_path = root / "manifest.json"
        if manifest_path.is_symlink():
            raise ValueError(f"symlinked portable shard manifest: {manifest_path}")
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except FileNotFoundError as error:
            raise FileNotFoundError(f"portable shard manifest is missing: {root}") from error
        except (json.JSONDecodeError, RecursionError) as error:
            raise ValueError("corrupt portable shard manifest") from error
        if not isinstance(manifest, dict) or not isinstance(manifest.get("shards"), list):
            raise ValueError("corrupt portable shard manifest")
        if manifest.get("schema") != PORTABLE_MANIFEST_SCHEMA:
            raise ValueError(
                f"unsupported portable shard manifest schema: {manifest.get('schema')}"
            )
        version = manifest.get("version")
        if isinstance(version, bool) or not isinstance(version, int) or version != 1:
            raise ValueError("unsupported portable shard manifest version")
        if manifest.get("format") == "mycs4":
            raise ValueError(
                "MYCS4 shard export needs a range reader, not load_portable"
            )
        try:
            spec = ShardSpec.from_dict(manifest["spec"])
            raw_dim = manifest["dim"]
            raw_count = manifest["shard_count"]
            if isinstance(raw_dim, bool) or isinstance(raw_count, bool):
                raise ValueError("boolean manifest counts are invalid")
            dim = int(raw_dim)
            shard_count = int(raw_count)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("corrupt portable shard manifest") from error
        if manifest.get("spec_hash") != spec.spec_hash():
            raise ValueError("portable shard spec hash mismatch")
        if dim != spec.dim:
            raise ValueError("portable shard dimension does not match spec")
        if shard_count != spec.shards or len(manifest["shards"]) != shard_count:
            raise ValueError("portable shard count does not match spec")

        self = cls.__new__(cls)
        self.root = root
        self.readonly = True
        self._lock = None
        self._closed = False
        self.search_workers = 1
        self.load_vectors = True
        self._pools = {}
        self.manifest_path = manifest_path
        self.spec = spec
        self.dim = dim
        storage = manifest.get("storage")
        if storage is not None and not isinstance(storage, dict):
            raise ValueError("corrupt portable shard manifest storage")
        self._storage = dict(storage or {})
        self.lane_visibility = normalize_visibility(
            manifest.get("lane_visibility", "public")
        )
        declared_lane = manifest.get("lane") if "lane" in manifest else ...
        declared_space = manifest.get("space") if "space" in manifest else ...
        self.shards: list[MyceliumKV] = []
        self._shard_hashes: list[str | None] = []
        seen_files: set[str] = set()
        for number, entry in enumerate(manifest["shards"]):
            if not isinstance(entry, dict) or not {"id", "file", "count", "sha256"} <= set(entry):
                raise ValueError("corrupt portable shard entry")
            entry_id = entry["id"]
            if (
                isinstance(entry_id, bool)
                or not isinstance(entry_id, int)
                or entry_id != number
            ):
                raise ValueError("portable shard ids must be contiguous and ordered")
            count = entry["count"]
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("corrupt portable shard entry")
            if not isinstance(entry["sha256"], str):
                raise ValueError("corrupt portable shard entry")
            if entry.get("codec") is not None and not isinstance(
                entry["codec"], str
            ):
                raise ValueError("corrupt portable shard entry")
            declared_bytes = entry.get("code_nbytes")
            if declared_bytes is not None and (
                isinstance(declared_bytes, bool)
                or not isinstance(declared_bytes, int)
                or declared_bytes <= 0
            ):
                raise ValueError("corrupt portable shard entry")
            name = entry["file"]
            if not _safe_file_name(name):
                raise ValueError(f"unsafe portable shard file: {name!r}")
            if name in seen_files:
                raise ValueError(f"duplicate portable shard file: {name}")
            seen_files.add(name)
            path = root / name
            if path.is_symlink():
                raise ValueError(f"symlinked portable shard file: {path}")
            if not path.is_file():
                raise ValueError(f"missing portable shard file: {path}")
            digest = sha256_file(path)
            if digest != entry["sha256"]:
                raise ValueError(f"portable shard checksum mismatch: {path}")
            index = self._storage.get("index", "flat")
            portable_options = {
                key: value
                for key, value in self._storage.items()
                if key in INDEX_KWARG_NAMES
            }
            store = MyceliumKV.from_portable(
                path, index=index, **portable_options
            )
            store.auto_flush = False
            if store.dim != dim:
                raise ValueError(f"portable shard dimension mismatch: {path}")
            if not store.compact:
                raise ValueError(f"portable shard is not compact: {path}")
            if count != len(store):
                raise ValueError(f"portable shard count mismatch: {path}")
            if entry.get("codec") is not None and store.compact_codec != entry["codec"]:
                raise ValueError(f"portable shard codec mismatch: {path}")
            codec_nbytes = getattr(store._codec, "nbytes", None)
            if declared_bytes is not None and codec_nbytes is not None:
                if declared_bytes != int(codec_nbytes):
                    raise ValueError(f"portable shard code width mismatch: {path}")
            self._check_storage(store, path)
            if declared_lane is not ...:
                actual_lane = None
                if store.compact:
                    residual = (
                        int(store.residual_bits)
                        if store.compact_codec in RESIDUAL_CODECS
                        else 0
                    )
                    try:
                        actual_lane = lane_block(
                            store.compact_codec,
                            store.dim,
                            store.compact_bits,
                            residual,
                        )
                    except ValueError:
                        actual_lane = None
                if actual_lane != declared_lane:
                    raise ValueError(f"portable shard lane mismatch: {path}")
            if declared_space is not ... and store.space != declared_space:
                raise ValueError(f"portable shard space mismatch: {path}")
            misplaced = [
                key for key in store.keys() if self.spec.shard_for(key) != number
            ]
            if misplaced:
                raise ValueError(
                    f"portable shard {number} holds keys routed elsewhere: {misplaced[:3]}"
                )
            self.shards.append(store)
            self._shard_hashes.append(digest)
        return self

    def _check_storage(self, store: MyceliumKV, path: Path) -> None:
        """The manifest must describe the codec each shard actually stores.

        The shard snapshot records its own codec; trusting manifest overrides
        would let a stale or edited manifest decode codes with the wrong codec.
        """
        _check_loaded_shard(store, self._storage, self.lane_visibility, path)

    def _check_writable(self) -> None:
        if self.readonly:
            raise PermissionError("sharded database is read-only")
        if getattr(self, "_closed", False):
            raise RuntimeError("sharded database is closed")

    def _pool_for(self, workers: int) -> ThreadPoolExecutor:
        size = min(workers, len(self.shards))
        pool = self._pools.get(size)
        if pool is None:
            pool = ThreadPoolExecutor(
                max_workers=size, thread_name_prefix="mycelium-shard"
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

    @property
    def storage(self) -> dict:
        return dict(self._storage)

    def shard_for(self, key: str) -> int:
        return self.spec.shard_for(key)

    def __len__(self) -> int:
        return sum(len(shard) for shard in self.shards)

    def __contains__(self, key: str) -> bool:
        return key in self.shards[self.shard_for(key)]

    def keys(self) -> list[str]:
        return sorted(key for shard in self.shards for key in shard.keys())

    def put(self, key: str, vector, payload=None) -> "ShardedDB":
        self._check_writable()
        self.shards[self.shard_for(key)].put(key, vector, payload)
        return self

    def put_many(self, keys, vectors, payloads=None) -> "ShardedDB":
        self._check_writable()
        key_list = list(keys)
        if len(key_list) != len(vectors):
            raise ValueError("keys must match the number of vectors")
        if payloads is None:
            payloads = [None] * len(key_list)
        if len(payloads) != len(key_list):
            raise ValueError("payloads must match the number of vectors")
        groups: dict[int, tuple[list[str], list, list]] = {
            number: ([], [], []) for number in range(self.spec.shards)
        }
        for key, vector, payload in zip(key_list, vectors, payloads):
            number = self.shard_for(key)
            groups[number][0].append(key)
            groups[number][1].append(vector)
            groups[number][2].append(payload)
        for number, (group_keys, group_vectors, group_payloads) in groups.items():
            if group_keys:
                self.shards[number].put_many(
                    group_keys, group_vectors, group_payloads
                )
        return self

    def get(self, key: str):
        return self.shards[self.shard_for(key)].get(key)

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
        """Count records across shards, optionally within key bounds."""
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

    def delete(self, key: str) -> "ShardedDB":
        self._check_writable()
        self.shards[self.shard_for(key)].delete(key)
        return self

    def _filtered_shard_keys(self, where, predicate) -> dict[int, list[str]]:
        filtered: dict[int, list[str]] = {}
        for number, shard in enumerate(self.shards):
            keys = _store_matching_keys(shard, where, predicate)
            if keys:
                filtered[number] = keys
        return filtered

    def search(
        self,
        vector,
        k: int = 10,
        search_workers: int | None = None,
        where=None,
        **search_kwargs,
    ) -> list[ShardedMatch]:
        """Return the global top-k across shards.

        ``where`` filters each shard before ranking. ``search_workers``
        overrides the handle default for this call. Parallel and sequential
        searches keep the same ``(distance, key)`` merge order.
        """
        workers = self.search_workers if search_workers is None else search_workers
        if (
            isinstance(workers, bool)
            or not isinstance(workers, int)
            or workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        predicate = compile_where(where)
        if where is not None and (
            isinstance(k, bool) or not isinstance(k, int) or k <= 0
        ):
            raise ValueError("k must be a positive integer")
        filtered = (
            self._filtered_shard_keys(where, predicate)
            if where is not None
            else None
        )
        work = sum(len(shard) for shard in self.shards) * self.dim
        matches = []

        def shard_matches(number: int, shard):
            if filtered is None:
                return shard.nearest(vector, k=k, **search_kwargs)
            keys = filtered.get(number)
            if not keys:
                return []
            return shard.nearest(vector, k=k, keys=keys, **search_kwargs)

        if workers <= 1 or len(self.shards) <= 1 or work < _FANOUT_MIN_WORK:
            for number, shard in enumerate(self.shards):
                for match in shard_matches(number, shard):
                    matches.append(
                        ShardedMatch(match.key, match.distance, match.payload, number)
                    )
        else:
            pool = self._pool_for(workers)
            futures = [
                (number, pool.submit(shard_matches, number, shard))
                for number, shard in enumerate(self.shards)
            ]
            for number, future in futures:
                for match in future.result():
                    matches.append(
                        ShardedMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )
        matches.sort(key=lambda match: (match.distance, match.key))
        return matches[:k]

    def search_batch(
        self,
        queries,
        k: int = 10,
        search_workers: int | None = None,
        batch_queries: bool = False,
        where=None,
        **search_kwargs,
    ) -> list[list[ShardedMatch]]:
        """Return the global top-k for each query in order.

        ``batch_queries=True`` sends the whole query list to each shard's
        ``nearest_batch`` once, which lets a graph index share one batch. The
        default keeps the per-query path and its timing shape. ``where``
        prefilters shards once and ranks only matching keys.
        """
        query_list = list(queries)
        if not query_list:
            return []
        workers = self.search_workers if search_workers is None else search_workers
        if (
            isinstance(workers, bool)
            or not isinstance(workers, int)
            or workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        if not isinstance(batch_queries, bool):
            raise ValueError("batch_queries must be a boolean")
        if where is None and not batch_queries:
            return [
                self.search(
                    query,
                    k=k,
                    search_workers=workers,
                    **search_kwargs,
                )
                for query in query_list
            ]
        predicate = compile_where(where)
        if where is not None and (
            isinstance(k, bool) or not isinstance(k, int) or k <= 0
        ):
            raise ValueError("k must be a positive integer")
        filtered = (
            self._filtered_shard_keys(where, predicate)
            if where is not None
            else None
        )

        work = sum(len(shard) for shard in self.shards) * self.dim
        results: list[list[ShardedMatch]] = [[] for _ in query_list]

        def collect(number: int, rows) -> None:
            for query_index, matches in enumerate(rows):
                for match in matches:
                    results[query_index].append(
                        ShardedMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )

        def shard_rows(number: int, shard):
            keys = None if filtered is None else filtered.get(number)
            if batch_queries:
                if filtered is None:
                    return shard.nearest_batch(
                        query_list, k=k, **search_kwargs
                    )
                if not keys:
                    return [[] for _ in query_list]
                return shard.nearest_batch_keys(
                    query_list, k=k, keys=keys, **search_kwargs
                )
            rows = []
            for query in query_list:
                if filtered is None:
                    rows.append(shard.nearest(query, k=k, **search_kwargs))
                elif keys:
                    rows.append(
                        shard.nearest(query, k=k, keys=keys, **search_kwargs)
                    )
                else:
                    rows.append([])
            return rows

        if workers <= 1 or len(self.shards) <= 1 or work < _FANOUT_MIN_WORK:
            for number, shard in enumerate(self.shards):
                collect(number, shard_rows(number, shard))
        else:
            pool = self._pool_for(workers)
            futures = [
                (number, pool.submit(shard_rows, number, shard))
                for number, shard in enumerate(self.shards)
            ]
            for number, future in futures:
                collect(number, future.result())
        for matches in results:
            matches.sort(key=lambda match: (match.distance, match.key))
            del matches[k:]
        return results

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
        """Return one globally key-ordered page across all shards."""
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

    def flush(self) -> Path:
        self._check_writable()

        def build_manifest(entries: list[dict]) -> dict:
            return {
                "schema": MANIFEST_SCHEMA,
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
            "lane_visibility": self.lane_visibility,
            "manifest": str(self.manifest_path),
        }

    def export_portable(
        self,
        output_dir,
        checksum: bool = True,
        fsync: bool = True,
        release_lane: bool = False,
        format: str = "mycs3",
    ) -> dict:
        """Write a top-level shard manifest plus one portable file per shard."""
        from ..portable import export_snapshot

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
        lane_visibility = None
        lane = None
        space = None
        lane_seen = False
        space_seen = False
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
            if lane_visibility is None:
                lane_visibility = detail["lane_visibility"]
            elif lane_visibility != detail["lane_visibility"]:
                raise ValueError("portable shard lane visibility mismatch")
            if not lane_seen:
                lane = detail["lane"]
                lane_seen = True
            elif lane != detail["lane"]:
                raise ValueError("portable shard lane mismatch")
            if not space_seen:
                space = detail["space"]
                space_seen = True
            elif space != detail["space"]:
                raise ValueError("portable shard space mismatch")
            entries.append(
                {
                    "id": number,
                    "file": target.name,
                    "count": len(shard),
                    "sha256": sha256_file(target),
                    "codec": shard.compact_codec,
                    "code_nbytes": detail["code_nbytes"],
                    "lane_id": (detail["lane"] or {}).get("lane_id"),
                    "spec_hash": (detail["lane"] or {}).get("spec_hash"),
                }
            )
        manifest = {
            "schema": "mycelium-shard-portable@1",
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

    def __enter__(self) -> "ShardedDB":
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


class ShardedSearch:
    """Read-only bounded search over an existing shard directory.

    ``ShardedDB`` opens every shard at construction. That is convenient for a
    local database, but a 10M full-vector shard set can exceed a laptop's
    memory before the first query. ``ShardedSearch`` keeps only
    ``resident_shards`` shards decoded at once and fans a batch of queries out
    to each resident group. Checksums, counts, dimensions, codecs, and key
    routing are checked when a group loads.

    Set ``resident_cache=True`` when repeated small batches should reuse loaded
    groups instead of reloading them. The option is off by default. When on,
    every loaded group stays decoded, so after one full fanout memory equals an
    all-shard handle. Each group load still uses at most ``resident_shards``
    shards at a time, and ``verify()`` always re-reads files from disk.
    """

    def __init__(
        self,
        root,
        dim: int | None = None,
        shards: int | None = None,
        load_vectors: bool = True,
        resident_shards: int | None = None,
        search_workers: int = 1,
        verify_checksums: bool = True,
        resident_cache: bool = False,
    ):
        if not isinstance(resident_cache, bool):
            raise ValueError("resident_cache must be a boolean")
        if (
            isinstance(search_workers, bool)
            or not isinstance(search_workers, int)
            or search_workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        if (
            resident_shards is not None
            and (
                isinstance(resident_shards, bool)
                or not isinstance(resident_shards, int)
                or resident_shards < 1
            )
        ):
            raise ValueError("resident_shards must be a positive integer")
        self.root = Path(root)
        self.manifest_path = self.root / "manifest.json"
        if not self.manifest_path.exists():
            raise FileNotFoundError(f"sharded database does not exist: {self.root}")
        self._lock = FileLock(shard_lock_path(self.root)).acquire(shared=True)
        self._closed = False
        try:
            (
                self._manifest,
                self.spec,
                self._storage,
                self.lane_visibility,
                self._entries,
            ) = _read_shard_manifest(self.root, dim=dim, shards=shards)
        except Exception:
            self._lock.release()
            self._closed = True
            raise
        self.dim = self.spec.dim
        self.load_vectors = bool(load_vectors)
        self.resident_shards = min(
            self.spec.shards,
            self.spec.shards if resident_shards is None else resident_shards,
        )
        self.search_workers = search_workers
        self.verify_checksums = bool(verify_checksums)
        self.resident_cache = resident_cache
        self.count = sum(int(entry.get("count", 0)) for entry in self._entries)
        self.last_timing: dict = {}
        self.last_query_ms: list[float] = []
        self.last_total_query_ms: list[float] = []
        self.last_batch_ms: float = 0.0
        self._pools: dict[int, ThreadPoolExecutor] = {}
        self._full_cache: list[MyceliumKV] | None = None
        self._group_cache: dict[int, MyceliumKV] = {}

    def _pool_for(self, workers: int) -> ThreadPoolExecutor:
        pool = self._pools.get(workers)
        if pool is None:
            pool = ThreadPoolExecutor(
                max_workers=workers, thread_name_prefix="mycelium-shard"
            )
            self._pools[workers] = pool
        return pool

    def _shutdown_pools(self) -> None:
        pools = getattr(self, "_pools", None)
        if not pools:
            return
        for pool in pools.values():
            pool.shutdown(wait=True)
        pools.clear()

    def __len__(self) -> int:
        return self.count

    @property
    def storage(self) -> dict:
        return dict(self._storage)

    def _cached_shard_count(self) -> int:
        if self._full_cache is not None:
            return len(self._full_cache)
        return len(self._group_cache)

    def stats(self) -> dict:
        return {
            "dim": self.dim,
            "shards": self.spec.shards,
            "count": self.count,
            "spec_hash": self.spec.spec_hash(),
            "resident_shards": self.resident_shards,
            "search_workers": self.search_workers,
            "load_vectors": self.load_vectors,
            "resident_cache": self.resident_cache,
            "cached_shards": self._cached_shard_count(),
            "lane_visibility": self.lane_visibility,
            "manifest": str(self.manifest_path),
        }

    def _check_open(self) -> None:
        if getattr(self, "_closed", False):
            raise RuntimeError("sharded search is closed")

    def _load(self, number: int, *, use_cache: bool = True) -> MyceliumKV:
        self._check_open()
        if use_cache:
            if self._full_cache is not None:
                return self._full_cache[number]
            cached = self._group_cache.get(number)
            if cached is not None:
                return cached
        entry = self._entries[number]
        path = self.root / entry["file"]
        if path.is_symlink():
            raise ValueError(f"symlinked shard file: {path}")
        if self.verify_checksums and sha256_file(path) != entry["sha256"]:
            raise ValueError(f"shard checksum mismatch: {path}")
        store = MyceliumKV.load(
            path,
            load_vectors=self.load_vectors,
            repair_wal=False,
        )
        store.auto_flush = False
        if store.dim != self.dim:
            raise ValueError(f"shard dimension mismatch: {path}")
        _check_loaded_shard(store, self._storage, self.lane_visibility, path)
        if "count" in entry and entry["count"] != store.snapshot_count:
            raise ValueError(f"shard count mismatch: {path}")
        misplaced = [
            key for key in store.keys() if self.spec.shard_for(key) != number
        ]
        if misplaced:
            raise ValueError(
                f"shard {number} holds keys routed elsewhere: {misplaced[:3]}"
            )
        return store

    def get(self, key: str):
        number = self.spec.shard_for(key)
        return self._load(number).get(key)

    def _filter_group(
        self, stores: list[MyceliumKV], numbers: list[int], where, predicate
    ) -> dict[int, list[str]] | None:
        if where is None:
            return None
        filtered: dict[int, list[str]] = {}
        for number, store in zip(numbers, stores):
            keys = _store_matching_keys(store, where, predicate)
            if keys:
                filtered[number] = keys
        return filtered

    def _search_group(
        self,
        stores: list[MyceliumKV],
        numbers: list[int],
        queries: list,
        k: int,
        search_kwargs: dict,
        where=None,
    ) -> tuple[list[list[ShardedMatch]], list[float]]:
        results: list[list[ShardedMatch]] = [[] for _ in queries]
        query_ms: list[float] = []
        workers = min(self.search_workers, len(stores))
        work = sum(len(store) for store in stores) * self.dim
        predicate = compile_where(where)
        filtered = self._filter_group(stores, numbers, where, predicate)

        def search_store(number: int, store: MyceliumKV, query):
            if filtered is None:
                return store.nearest(query, k=k, **search_kwargs)
            keys = filtered.get(number)
            if not keys:
                return []
            return store.nearest(query, k=k, keys=keys, **search_kwargs)

        if workers <= 1 or len(stores) <= 1 or work < _FANOUT_MIN_WORK:
            for query_index, query in enumerate(queries):
                started = time.perf_counter()
                for number, store in zip(numbers, stores):
                    for match in search_store(number, store, query):
                        results[query_index].append(
                            ShardedMatch(
                                match.key, match.distance, match.payload, number
                            )
                        )
                query_ms.append((time.perf_counter() - started) * 1000.0)
            return results, query_ms

        pool = self._pool_for(workers)
        for query_index, query in enumerate(queries):
            started = time.perf_counter()
            futures = [
                (number, pool.submit(search_store, number, store, query))
                for number, store in zip(numbers, stores)
            ]
            for number, future in futures:
                for match in future.result():
                    results[query_index].append(
                        ShardedMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )
            query_ms.append((time.perf_counter() - started) * 1000.0)
        return results, query_ms

    def _search_group_batch(
        self,
        stores: list[MyceliumKV],
        numbers: list[int],
        queries: list,
        k: int,
        search_kwargs: dict,
        where=None,
    ) -> list[list[ShardedMatch]]:
        results: list[list[ShardedMatch]] = [[] for _ in queries]
        workers = min(self.search_workers, len(stores))
        work = sum(len(store) for store in stores) * self.dim
        predicate = compile_where(where)
        filtered = self._filter_group(stores, numbers, where, predicate)

        def collect(number: int, rows) -> None:
            for query_index, matches in enumerate(rows):
                for match in matches:
                    results[query_index].append(
                        ShardedMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )

        def batch_rows(number: int, store: MyceliumKV):
            if filtered is None:
                return store.nearest_batch(queries, k=k, **search_kwargs)
            keys = filtered.get(number)
            if not keys:
                return [[] for _ in queries]
            return store.nearest_batch_keys(
                queries, k=k, keys=keys, **search_kwargs
            )

        if workers <= 1 or len(stores) <= 1 or work < _FANOUT_MIN_WORK:
            for number, store in zip(numbers, stores):
                collect(number, batch_rows(number, store))
            return results
        pool = self._pool_for(workers)
        futures = [
            (number, pool.submit(batch_rows, number, store))
            for number, store in zip(numbers, stores)
        ]
        for number, future in futures:
            collect(number, future.result())
        return results

    def search_batch(
        self,
        queries,
        k: int = 10,
        batch_queries: bool = False,
        where=None,
        **search_kwargs,
    ) -> list[list[ShardedMatch]]:
        """Search a batch while keeping one resident shard group at a time.

        ``batch_queries=True`` sends the whole query list to each shard's
        ``nearest_batch`` once, which lets a graph index share one batch
        search. The default keeps per-query latency measurement. ``where``
        filters each shard before ranking.
        """
        self._check_open()
        query_list = list(queries)
        if not query_list:
            return []
        results: list[list[ShardedMatch]] = [[] for _ in query_list]
        load_s = 0.0
        search_s = 0.0
        query_ms: list[float] = []
        total_query_ms = [0.0] * len(query_list)
        groups = 0
        loaded_shards = 0
        cache_hits = 0
        keep_all = self.resident_shards >= self.spec.shards
        for start in range(0, self.spec.shards, self.resident_shards):
            numbers = list(
                range(start, min(start + self.resident_shards, self.spec.shards))
            )
            stores: list[MyceliumKV] = []
            started = time.perf_counter()
            try:
                if self._full_cache is not None and start == 0:
                    stores = self._full_cache
                    cache_hits += len(numbers)
                elif self.resident_cache:
                    missing = []
                    for number in numbers:
                        if number in self._group_cache:
                            cache_hits += 1
                        else:
                            missing.append(number)
                    if missing:
                        loaded = _run_shard_loads(
                            [
                                lambda number=number: self._load(
                                    number, use_cache=False
                                )
                                for number in missing
                            ],
                            work_bytes=sum(
                                (
                                    self.root / self._entries[number]["file"]
                                ).stat().st_size
                                for number in missing
                            ),
                        )
                        for number, store in zip(missing, loaded):
                            self._group_cache[number] = store
                        loaded_shards += len(loaded)
                    stores = [self._group_cache[number] for number in numbers]
                    if keep_all:
                        self._full_cache = stores
                else:
                    stores = _run_shard_loads(
                        [
                            lambda number=number: self._load(number)
                            for number in numbers
                        ],
                        work_bytes=sum(
                            (self.root / self._entries[number]["file"]).stat().st_size
                            for number in numbers
                        ),
                    )
                    loaded_shards += len(stores)
                    if keep_all:
                        self._full_cache = stores
                load_s += time.perf_counter() - started
                started = time.perf_counter()
                if batch_queries:
                    group_results = self._search_group_batch(
                        stores, numbers, query_list, k, search_kwargs, where
                    )
                    group_ms = None
                else:
                    group_results, group_ms = self._search_group(
                        stores, numbers, query_list, k, search_kwargs, where
                    )
                search_s += time.perf_counter() - started
                groups += 1
                for query_index, matches in enumerate(group_results):
                    results[query_index].extend(matches)
                    if group_ms is not None:
                        total_query_ms[query_index] += group_ms[query_index]
                if group_ms is not None:
                    query_ms.extend(group_ms)
            finally:
                if not keep_all and not self.resident_cache:
                    stores.clear()
        for matches in results:
            matches.sort(key=lambda match: (match.distance, match.key))
            del matches[k:]
        timing = {
            "load_s": load_s,
            "search_s": search_s,
            "groups": groups,
            "loaded_shards": loaded_shards,
            "cache_hits": cache_hits,
            "cached_shards": self._cached_shard_count(),
        }
        if batch_queries:
            self.last_timing = {
                "load_s": load_s,
                "batch_s": search_s,
                "groups": groups,
                "loaded_shards": loaded_shards,
                "cache_hits": cache_hits,
                "cached_shards": self._cached_shard_count(),
            }
            self.last_batch_ms = search_s * 1000.0
            self.last_query_ms = []
            self.last_total_query_ms = []
        else:
            self.last_timing = timing
            self.last_batch_ms = 0.0
            self.last_query_ms = query_ms
            self.last_total_query_ms = total_query_ms
        return results

    def search(self, vector, k: int = 10, **search_kwargs) -> list[ShardedMatch]:
        return self.search_batch([vector], k=k, **search_kwargs)[0]

    def verify(self) -> dict:
        """Load every shard once and validate its checksum and metadata."""
        self._check_open()
        counts: list[int] = []
        for number in range(self.spec.shards):
            store = self._load(number, use_cache=False)
            counts.append(len(store))
            del store
        return {
            "ok": True,
            "shards": self.spec.shards,
            "count": sum(counts),
            "distribution": counts,
        }

    def __enter__(self) -> "ShardedSearch":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> Path:
        lock = getattr(self, "_lock", None)
        self._closed = True
        self._full_cache = None
        self._group_cache.clear()
        self._shutdown_pools()
        if lock is not None:
            self._lock = None
            lock.release()
        return self.manifest_path
