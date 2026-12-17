"""Small, local, shard-aware database contract.

Shards are assigned by a stable hash of the document key. This is storage
routing, not vector-space partitioning (IVF cells remain a search concern).
Each shard is a normal ``MyceliumKV`` snapshot; the directory adds a checksummed
manifest and a global top-k fanout.

Outside this shard layer: network shards, shard replication, cross-shard
transactions, online rebalancing, and consistency protocols.
"""

from __future__ import annotations

import gc
import hashlib
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from .kv import MyceliumKV
from .lane_scope import normalize_visibility
from .receipt import lane_block

MANIFEST_SCHEMA = "mycelium-shard-manifest@1"
PORTABLE_MANIFEST_SCHEMA = "mycelium-shard-portable@1"
SHARD_SCHEMA = "mycelium-shard@1"


def _reject_constant(value: str):
    raise ValueError(f"shard manifest has a non-finite number: {value}")


def _safe_file_name(name) -> bool:
    return (
        isinstance(name, str)
        and bool(name)
        and name not in (".", "..")
        and Path(name).name == name
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _read_shard_manifest(
    root: Path, dim: int | None = None, shards: int | None = None
) -> tuple[dict, ShardSpec, dict, str, list[dict]]:
    """Read and structurally validate a standard shard manifest.

    Checksums are deliberately not read here: a bounded search handle verifies
    each shard when it loads it, so opening a 10M shard set does not touch
    every shard file.
    """
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"sharded database does not exist: {root}")
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except json.JSONDecodeError as error:
        raise ValueError("corrupt shard manifest") from error
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("shards"), list
    ):
        raise ValueError("corrupt shard manifest")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError("unsupported shard manifest schema")
    try:
        spec = ShardSpec.from_dict(manifest["spec"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("corrupt shard manifest") from error
    if manifest.get("spec_hash") != spec.spec_hash():
        raise ValueError("shard spec hash mismatch")
    if dim is not None and dim != spec.dim:
        raise ValueError(f"shard dimension is {spec.dim}, not {dim}")
    if shards is not None and shards != spec.shards:
        raise ValueError(f"shard count is {spec.shards}, not {shards}")
    storage = manifest.get("storage")
    if not isinstance(storage, dict):
        raise ValueError("corrupt shard manifest storage")
    visibility = normalize_visibility(storage.get("lane_visibility", "public"))
    entries: list[dict] = []
    seen_files: set[str] = set()
    for number, entry in enumerate(manifest["shards"]):
        if not isinstance(entry, dict) or not {"id", "file", "sha256"} <= set(entry):
            raise ValueError("corrupt shard manifest entry")
        if int(entry["id"]) != number:
            raise ValueError("shard ids must be contiguous and ordered")
        name = entry["file"]
        if not _safe_file_name(name):
            raise ValueError(f"unsafe shard file: {name!r}")
        if name in seen_files:
            raise ValueError(f"duplicate shard file: {name}")
        seen_files.add(name)
        path = root / name
        if not path.is_file():
            raise ValueError(f"missing shard file: {path}")
        entries.append(dict(entry))
    if len(entries) != spec.shards:
        raise ValueError("manifest shard count mismatch")
    return manifest, spec, dict(storage), visibility, entries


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
        if store.compact_bits != int(
            storage.get("compact_bits", store.compact_bits)
        ):
            raise ValueError(f"shard base bits do not match manifest: {path}")
        if store.residual_bits != int(
            storage.get("residual_bits", store.residual_bits)
        ):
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
        self.manifest_path = self.root / "manifest.json"
        if readonly and not self.manifest_path.exists():
            raise FileNotFoundError(f"sharded database does not exist: {self.root}")
        self.root.mkdir(parents=True, exist_ok=True)
        if self.manifest_path.exists():
            try:
                manifest = json.loads(
                    self.manifest_path.read_text(encoding="utf-8"),
                    parse_constant=_reject_constant,
                )
            except json.JSONDecodeError as error:
                raise ValueError("corrupt shard manifest") from error
            if not isinstance(manifest, dict) or not isinstance(
                manifest.get("shards"), list
            ):
                raise ValueError("corrupt shard manifest")
            if manifest.get("schema") != MANIFEST_SCHEMA:
                raise ValueError("unsupported shard manifest schema")
            try:
                spec = ShardSpec.from_dict(manifest["spec"])
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError("corrupt shard manifest") from error
            if manifest.get("spec_hash") != spec.spec_hash():
                raise ValueError("shard spec hash mismatch")
            self.spec = spec
            if dim is not None and dim != self.spec.dim:
                raise ValueError(f"shard dimension is {self.spec.dim}, not {dim}")
            if shards is not None and shards != self.spec.shards:
                raise ValueError(f"shard count is {self.spec.shards}, not {shards}")
            self.dim = self.spec.dim
            storage = manifest.get("storage")
            if not isinstance(storage, dict):
                raise ValueError("corrupt shard manifest storage")
            self._storage = dict(storage)
            self.lane_visibility = normalize_visibility(
                self._storage.get("lane_visibility", "public")
            )
            self.shards: list[MyceliumKV] = []
            seen_files: set[str] = set()
            for number, entry in enumerate(manifest["shards"]):
                if not isinstance(entry, dict) or not {
                    "id",
                    "file",
                    "sha256",
                } <= set(entry):
                    raise ValueError("corrupt shard manifest entry")
                if int(entry["id"]) != number:
                    raise ValueError("shard ids must be contiguous and ordered")
                name = entry["file"]
                if not _safe_file_name(name):
                    raise ValueError(f"unsafe shard file: {name!r}")
                if name in seen_files:
                    raise ValueError(f"duplicate shard file: {name}")
                seen_files.add(name)
                path = self.root / name
                if not path.is_file():
                    raise ValueError(f"missing shard file: {path}")
                if _sha256_file(path) != entry["sha256"]:
                    raise ValueError(f"shard checksum mismatch: {path}")
                store = MyceliumKV.load(path, load_vectors=load_vectors)
                store.auto_flush = False
                if store.dim != self.dim:
                    raise ValueError(f"shard dimension mismatch: {path}")
                self._check_storage(store, path)
                misplaced = [
                    key for key in store.keys() if self.spec.shard_for(key) != number
                ]
                if misplaced:
                    raise ValueError(
                        f"shard {number} holds keys routed elsewhere: {misplaced[:3]}"
                    )
                if "count" in entry and int(entry["count"]) != len(store):
                    raise ValueError(f"shard count mismatch: {path}")
                self.shards.append(store)
            if len(self.shards) != self.spec.shards:
                raise ValueError("manifest shard count mismatch")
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

    @classmethod
    def load_portable(cls, directory) -> "ShardedDB":
        """Read a ``mycelium-shard-portable@1`` export without trusting it.

        This is the Python counterpart to the Node ``ShardedSnapshot`` reader.
        It verifies the manifest, every shard checksum, lane, count, dimension,
        and key routing before returning a read-only handle.
        """
        root = Path(directory)
        manifest_path = root / "manifest.json"
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except FileNotFoundError as error:
            raise FileNotFoundError(f"portable shard manifest is missing: {root}") from error
        except json.JSONDecodeError as error:
            raise ValueError("corrupt portable shard manifest") from error
        if not isinstance(manifest, dict) or not isinstance(manifest.get("shards"), list):
            raise ValueError("corrupt portable shard manifest")
        if manifest.get("schema") != PORTABLE_MANIFEST_SCHEMA:
            raise ValueError(
                f"unsupported portable shard manifest schema: {manifest.get('schema')}"
            )
        if int(manifest.get("version", 0)) != 1:
            raise ValueError("unsupported portable shard manifest version")
        if manifest.get("format") == "mycs4":
            raise ValueError(
                "MYCS4 shard export needs a range reader, not load_portable"
            )
        try:
            spec = ShardSpec.from_dict(manifest["spec"])
            dim = int(manifest["dim"])
            shard_count = int(manifest["shard_count"])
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
        self.search_workers = 1
        self.load_vectors = True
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
        seen_files: set[str] = set()
        for number, entry in enumerate(manifest["shards"]):
            if not isinstance(entry, dict) or not {"id", "file", "count", "sha256"} <= set(entry):
                raise ValueError("corrupt portable shard entry")
            if int(entry["id"]) != number:
                raise ValueError("portable shard ids must be contiguous and ordered")
            name = entry["file"]
            if not _safe_file_name(name):
                raise ValueError(f"unsafe portable shard file: {name!r}")
            if name in seen_files:
                raise ValueError(f"duplicate portable shard file: {name}")
            seen_files.add(name)
            path = root / name
            if not path.is_file():
                raise ValueError(f"missing portable shard file: {path}")
            if _sha256_file(path) != entry["sha256"]:
                raise ValueError(f"portable shard checksum mismatch: {path}")
            store = MyceliumKV.from_portable(path)
            store.auto_flush = False
            if store.dim != dim:
                raise ValueError(f"portable shard dimension mismatch: {path}")
            if not store.compact:
                raise ValueError(f"portable shard is not compact: {path}")
            if int(entry["count"]) != len(store):
                raise ValueError(f"portable shard count mismatch: {path}")
            if entry.get("codec") is not None and store.compact_codec != entry["codec"]:
                raise ValueError(f"portable shard codec mismatch: {path}")
            codec_nbytes = getattr(store._codec, "nbytes", None)
            if entry.get("code_nbytes") is not None and codec_nbytes is not None:
                if int(entry["code_nbytes"]) != int(codec_nbytes):
                    raise ValueError(f"portable shard code width mismatch: {path}")
            self._check_storage(store, path)
            if declared_lane is not ...:
                actual_lane = None
                if store.compact:
                    residual = (
                        int(store.residual_bits)
                        if store.compact_codec == "packed-residual-e8"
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

    def count(self, where=None, *, prefix=None, after=None, before=None) -> int:
        """Count records across shards, optionally within key bounds."""
        from ..filters import compile_where

        if prefix is not None and not isinstance(prefix, str):
            raise ValueError("prefix must be a string or None")
        if after is not None and not isinstance(after, str):
            raise ValueError("after must be a string or None")
        if before is not None and not isinstance(before, str):
            raise ValueError("before must be a string or None")
        predicate = compile_where(where)
        count = 0
        for shard in self.shards:
            for key in shard.keys():
                if prefix is not None and not key.startswith(prefix):
                    continue
                if after is not None and key <= after:
                    continue
                if before is not None and key >= before:
                    continue
                if predicate is not None and not predicate(shard.get(key)[1]):
                    continue
                count += 1
        return count

    def delete(self, key: str) -> "ShardedDB":
        self._check_writable()
        self.shards[self.shard_for(key)].delete(key)
        return self

    def search(
        self,
        vector,
        k: int = 10,
        search_workers: int | None = None,
        **search_kwargs,
    ) -> list[ShardedMatch]:
        """Return the global top-k across shards.

        ``search_workers`` overrides the handle default for this call. Parallel
        and sequential searches keep the same ``(distance, key)`` merge order.
        """
        workers = self.search_workers if search_workers is None else search_workers
        if (
            isinstance(workers, bool)
            or not isinstance(workers, int)
            or workers < 1
        ):
            raise ValueError("search_workers must be a positive integer")
        matches = []
        if workers <= 1 or len(self.shards) <= 1:
            for number, shard in enumerate(self.shards):
                for match in shard.nearest(vector, k=k, **search_kwargs):
                    matches.append(
                        ShardedMatch(match.key, match.distance, match.payload, number)
                    )
        else:
            with ThreadPoolExecutor(
                max_workers=min(workers, len(self.shards))
            ) as pool:
                futures = [
                    pool.submit(shard.nearest, vector, k=k, **search_kwargs)
                    for shard in self.shards
                ]
                for number, future in enumerate(futures):
                    for match in future.result():
                        matches.append(
                            ShardedMatch(
                                match.key, match.distance, match.payload, number
                            )
                        )
        matches.sort(key=lambda match: (match.distance, match.key))
        return matches[:k]

    def flush(self) -> Path:
        self._check_writable()
        entries = []
        for number, shard in enumerate(self.shards):
            path = shard.flush()
            entries.append(
                {
                    "id": number,
                    "file": path.name,
                    "count": len(shard),
                    "sha256": _sha256_file(path),
                }
            )
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "spec": self.spec.to_dict(),
            "spec_hash": self.spec.spec_hash(),
            "storage": self._storage,
            "shards": entries,
        }
        temporary = self.manifest_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.manifest_path)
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
                    "sha256": _sha256_file(target),
                    "codec": self._storage.get("compact_codec", "packed-residual-e8"),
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
        temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, output / "manifest.json")
        return manifest

    def close(self) -> Path:
        if self.readonly:
            return self.manifest_path
        return self.flush()


class ShardedSearch:
    """Read-only bounded search over an existing shard directory.

    ``ShardedDB`` opens every shard at construction. That is convenient for a
    local database, but a 10M full-vector shard set can exceed a laptop's
    memory before the first query. ``ShardedSearch`` keeps only
    ``resident_shards`` shards decoded at once and fans a batch of queries out
    to each resident group. Checksums, counts, dimensions, codecs, and key
    routing are checked when a group loads.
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
    ):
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
        (
            self._manifest,
            self.spec,
            self._storage,
            self.lane_visibility,
            self._entries,
        ) = _read_shard_manifest(self.root, dim=dim, shards=shards)
        self.manifest_path = self.root / "manifest.json"
        self.dim = self.spec.dim
        self.load_vectors = bool(load_vectors)
        self.resident_shards = min(
            self.spec.shards,
            self.spec.shards if resident_shards is None else resident_shards,
        )
        self.search_workers = search_workers
        self.verify_checksums = bool(verify_checksums)
        self.count = sum(int(entry.get("count", 0)) for entry in self._entries)
        self.last_timing: dict = {}
        self.last_query_ms: list[float] = []
        self.last_total_query_ms: list[float] = []
        self.last_batch_ms: float = 0.0

    def __len__(self) -> int:
        return self.count

    @property
    def storage(self) -> dict:
        return dict(self._storage)

    def stats(self) -> dict:
        return {
            "dim": self.dim,
            "shards": self.spec.shards,
            "count": self.count,
            "spec_hash": self.spec.spec_hash(),
            "resident_shards": self.resident_shards,
            "search_workers": self.search_workers,
            "load_vectors": self.load_vectors,
            "lane_visibility": self.lane_visibility,
            "manifest": str(self.manifest_path),
        }

    def _load(self, number: int) -> MyceliumKV:
        entry = self._entries[number]
        path = self.root / entry["file"]
        if self.verify_checksums and _sha256_file(path) != entry["sha256"]:
            raise ValueError(f"shard checksum mismatch: {path}")
        store = MyceliumKV.load(path, load_vectors=self.load_vectors)
        store.auto_flush = False
        if store.dim != self.dim:
            raise ValueError(f"shard dimension mismatch: {path}")
        _check_loaded_shard(store, self._storage, self.lane_visibility, path)
        if "count" in entry and int(entry["count"]) != len(store):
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

    def _search_group(
        self,
        stores: list[MyceliumKV],
        numbers: list[int],
        queries: list,
        k: int,
        search_kwargs: dict,
    ) -> tuple[list[list[ShardedMatch]], list[float]]:
        results: list[list[ShardedMatch]] = [[] for _ in queries]
        query_ms: list[float] = []
        workers = min(self.search_workers, len(stores))
        if workers <= 1 or len(stores) <= 1:
            for query_index, query in enumerate(queries):
                started = time.perf_counter()
                for number, store in zip(numbers, stores):
                    for match in store.nearest(query, k=k, **search_kwargs):
                        results[query_index].append(
                            ShardedMatch(
                                match.key, match.distance, match.payload, number
                            )
                        )
                query_ms.append((time.perf_counter() - started) * 1000.0)
            return results, query_ms

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for query_index, query in enumerate(queries):
                started = time.perf_counter()
                futures = [
                    pool.submit(store.nearest, query, k=k, **search_kwargs)
                    for store in stores
                ]
                for number, future in zip(numbers, futures):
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
    ) -> list[list[ShardedMatch]]:
        results: list[list[ShardedMatch]] = [[] for _ in queries]
        workers = min(self.search_workers, len(stores))

        def collect(number: int, rows) -> None:
            for query_index, matches in enumerate(rows):
                for match in matches:
                    results[query_index].append(
                        ShardedMatch(
                            match.key, match.distance, match.payload, number
                        )
                    )

        if workers <= 1 or len(stores) <= 1:
            for number, store in zip(numbers, stores):
                collect(number, store.nearest_batch(queries, k=k, **search_kwargs))
            return results
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(
                    store.nearest_batch, queries, k=k, **search_kwargs
                )
                for store in stores
            ]
            for number, future in zip(numbers, futures):
                collect(number, future.result())
        return results

    def search_batch(
        self,
        queries,
        k: int = 10,
        batch_queries: bool = False,
        **search_kwargs,
    ) -> list[list[ShardedMatch]]:
        """Search a batch while keeping one resident shard group at a time.

        ``batch_queries=True`` sends the whole query list to each shard's
        ``nearest_batch`` once, which lets a graph index share one batch
        search. The default keeps per-query latency measurement.
        """
        query_list = list(queries)
        if not query_list:
            return []
        results: list[list[ShardedMatch]] = [[] for _ in query_list]
        load_s = 0.0
        search_s = 0.0
        query_ms: list[float] = []
        total_query_ms = [0.0] * len(query_list)
        groups = 0
        for start in range(0, self.spec.shards, self.resident_shards):
            numbers = list(
                range(start, min(start + self.resident_shards, self.spec.shards))
            )
            stores: list[MyceliumKV] = []
            started = time.perf_counter()
            try:
                for number in numbers:
                    stores.append(self._load(number))
                load_s += time.perf_counter() - started
                started = time.perf_counter()
                if batch_queries:
                    group_results = self._search_group_batch(
                        stores, numbers, query_list, k, search_kwargs
                    )
                    group_ms = None
                else:
                    group_results, group_ms = self._search_group(
                        stores, numbers, query_list, k, search_kwargs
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
                stores.clear()
                gc.collect()
        for matches in results:
            matches.sort(key=lambda match: (match.distance, match.key))
            del matches[k:]
        if batch_queries:
            self.last_timing = {
                "load_s": load_s,
                "batch_s": search_s,
                "groups": groups,
            }
            self.last_batch_ms = search_s * 1000.0
            self.last_query_ms = []
            self.last_total_query_ms = []
        else:
            self.last_timing = {
                "load_s": load_s,
                "search_s": search_s,
                "groups": groups,
            }
            self.last_batch_ms = 0.0
            self.last_query_ms = query_ms
            self.last_total_query_ms = total_query_ms
        return results

    def search(self, vector, k: int = 10, **search_kwargs) -> list[ShardedMatch]:
        return self.search_batch([vector], k=k, **search_kwargs)[0]

    def verify(self) -> dict:
        """Load every shard once and validate its checksum and metadata."""
        counts: list[int] = []
        for number in range(self.spec.shards):
            store = self._load(number)
            counts.append(len(store))
            del store
            gc.collect()
        return {
            "ok": True,
            "shards": self.spec.shards,
            "count": sum(counts),
            "distribution": counts,
        }

    def close(self) -> Path:
        return self.manifest_path
