"""One flexible collection contract across local and sharded handles.

The core database classes keep their existing constructors and storage formats.
This module adds a shared read/query surface (:class:`Collection`), JSON-safe
capability metadata, and :func:`open_collection`, which chooses the right handle
for a local snapshot, shard directory, vector shard directory, or portable
snapshot.

The module never imports ``mycelium_ext``. It also never loads code named by a
manifest or a path: the manifest schema only selects a built-in handle type.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .portable import PORTABLE_MAGICS as _PORTABLE_MAGICS

__all__ = ["Collection", "collection_capabilities", "open_collection"]


def _reject_constant(value: str):
    raise ValueError(f"collection manifest has a non-finite number: {value}")


@runtime_checkable
class Collection(Protocol):
    """Common query and lifecycle surface shared by collection handles."""

    dim: int

    def __len__(self) -> int: ...

    def __contains__(self, key: str) -> bool: ...

    def get(self, key: str): ...

    def search(self, vector, k: int = 10, **kwargs): ...

    def search_batch(self, vectors, k: int = 10, **kwargs): ...

    def count(self, where=None, **kwargs) -> int: ...

    def scan(self, **kwargs): ...

    def stats(self) -> dict: ...

    def close(self): ...

    def __enter__(self) -> "Collection": ...

    def __exit__(self, exc_type, exc, traceback) -> Any: ...


def _safe_len(obj) -> int | None:
    try:
        return int(len(obj))
    except Exception:
        return None


def _safe_int(value) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_str(value) -> str | None:
    return value if isinstance(value, str) else None


def _safe_bool(value) -> bool | None:
    return value if isinstance(value, bool) else None


def _supports(**overrides: bool) -> dict[str, bool]:
    supports = {
        "search": False,
        "filters": False,
        "batch_search": False,
        "count": False,
        "scan": False,
        "writes": False,
        "transactions": False,
        "backup": False,
        "branches": False,
        "portable_export": False,
        "range_reads": False,
    }
    supports.update(overrides)
    return supports


def _primary_capabilities(obj) -> dict:
    """Classify a built-in handle and collect its JSON-safe facts."""
    from .db import MyceliumDB
    from .portable_reader import PortableSnapshot
    from .store.kv import MyceliumKV
    from .store.sharding import ShardedDB, ShardedSearch
    from .transactions import Transaction
    from .vector_shard import VectorShardedDB, VectorShardedRemote

    if isinstance(obj, MyceliumDB):
        store = getattr(obj, "store", None)
        portable = bool(getattr(obj, "portable", False))
        readonly = bool(getattr(obj, "readonly", False))
        writable = not readonly and not portable
        return {
            "kind": "portable" if portable else "local",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": 1,
            "index": _safe_str(getattr(store, "index_name", None)),
            "format": "portable" if portable else "snapshot",
            "writable": writable,
            "readonly": readonly,
            "space": _safe_str(getattr(obj, "space", None)),
            "lane_visibility": _safe_str(
                getattr(store, "lane_visibility", None)
            ),
            "supports": _supports(
                search=True,
                filters=True,
                batch_search=True,
                count=True,
                scan=True,
                writes=writable,
                transactions=writable,
                backup=writable,
                branches=writable,
                portable_export=writable,
            ),
        }
    if isinstance(obj, ShardedDB):
        readonly = bool(getattr(obj, "readonly", False))
        storage = getattr(obj, "_storage", {}) or {}
        spec = getattr(obj, "spec", None)
        shards = getattr(spec, "shards", None)
        compact = all(
            bool(getattr(shard, "compact", False))
            for shard in getattr(obj, "shards", [])
        )
        return {
            "kind": "key_sharded",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": _safe_int(shards),
            "index": _safe_str(storage.get("index")),
            "format": "shard_directory",
            "writable": not readonly,
            "readonly": readonly,
            "lane_visibility": _safe_str(
                getattr(obj, "lane_visibility", None)
            ),
            "supports": _supports(
                search=True,
                filters=True,
                batch_search=True,
                count=True,
                scan=True,
                writes=not readonly,
                transactions=False,
                backup=False,
                branches=False,
                portable_export=compact,
            ),
        }
    if isinstance(obj, ShardedSearch):
        storage = getattr(obj, "_storage", {}) or {}
        spec = getattr(obj, "spec", None)
        return {
            "kind": "key_sharded_search",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": _safe_int(getattr(spec, "shards", None)),
            "index": _safe_str(storage.get("index")),
            "format": "shard_directory",
            "writable": False,
            "readonly": True,
            "resident_shards": _safe_int(
                getattr(obj, "resident_shards", None)
            ),
            "search_workers": _safe_int(getattr(obj, "search_workers", None)),
            "lane_visibility": _safe_str(
                getattr(obj, "lane_visibility", None)
            ),
            "supports": _supports(
                search=True,
                filters=True,
                batch_search=True,
            ),
        }
    if isinstance(obj, VectorShardedDB):
        readonly = bool(getattr(obj, "readonly", False))
        storage = getattr(obj, "_storage", {}) or {}
        spec = getattr(obj, "spec", None)
        compact = all(
            bool(getattr(shard, "compact", False))
            for shard in getattr(obj, "shards", [])
        )
        return {
            "kind": "vector_sharded",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": _safe_int(getattr(spec, "shards", None)),
            "index": _safe_str(storage.get("index")),
            "format": "shard_directory",
            "metric": _safe_str(getattr(spec, "metric", None)),
            "writable": not readonly,
            "readonly": readonly,
            "supports": _supports(
                search=True,
                filters=True,
                batch_search=True,
                count=True,
                scan=True,
                writes=not readonly,
                portable_export=compact,
            ),
        }
    if isinstance(obj, VectorShardedRemote):
        spec = getattr(obj, "spec", None)
        manifest = getattr(obj, "manifest", {}) or {}
        return {
            "kind": "vector_sharded_remote",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": _safe_int(getattr(spec, "shards", None)),
            "format": _safe_str(manifest.get("format")) or "mycs4",
            "metric": _safe_str(getattr(spec, "metric", None)),
            "writable": False,
            "readonly": True,
            "supports": _supports(
                range_reads=True,
                portable_export=False,
            ),
        }
    if isinstance(obj, Transaction):
        readonly = bool(getattr(obj, "readonly", False))
        closed = bool(getattr(obj, "closed", False))
        return {
            "kind": "transaction",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": 1,
            "index": "flat",
            "writable": not readonly and not closed,
            "readonly": readonly,
            "closed": closed,
            "supports": _supports(
                filters=True,
                scan=True,
                writes=not readonly and not closed,
            ),
        }
    if isinstance(obj, PortableSnapshot):
        return {
            "kind": "portable_snapshot",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": 1,
            "index": "flat",
            "format": _safe_str(getattr(obj, "format", None)),
            "writable": False,
            "readonly": True,
            "space": _safe_str(getattr(obj, "space", None)),
            "supports": _supports(search=True),
        }
    if isinstance(obj, MyceliumKV):
        return {
            "kind": "kv",
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": 1,
            "index": _safe_str(getattr(obj, "index_name", None)),
            "writable": bool(getattr(obj, "path", None) is not None)
            or bool(getattr(obj, "auto_flush", False)),
            "readonly": False,
            "space": _safe_str(getattr(obj, "space", None)),
            "lane_visibility": _safe_str(
                getattr(obj, "lane_visibility", None)
            ),
            "supports": _supports(
                search=True,
                batch_search=True,
                writes=True,
            ),
        }
    return {}


def collection_capabilities(obj) -> dict:
    """Return JSON-safe capability metadata for a collection-like handle.

    Unknown handles still get a stable report derived from their attributes and
    public methods. Every value is a JSON primitive, list, or object so the
    result can be sent in an HTTP response or stored in a receipt.
    """
    data = _primary_capabilities(obj)
    if not data:
        readonly = _safe_bool(getattr(obj, "readonly", None))
        closed = _safe_bool(getattr(obj, "closed", None))
        supports = _supports(
            search=callable(getattr(obj, "search", None)),
            filters=callable(getattr(obj, "search", None))
            and callable(getattr(obj, "count", None)),
            batch_search=callable(getattr(obj, "search_batch", None)),
            count=callable(getattr(obj, "count", None)),
            scan=callable(getattr(obj, "scan", None)),
            writes=callable(getattr(obj, "put", None)) and readonly is not True,
        )
        data = {
            "kind": type(obj).__name__.lower(),
            "dim": _safe_int(getattr(obj, "dim", None)),
            "count": _safe_len(obj),
            "shards": None,
            "writable": (not readonly) if readonly is not None else None,
            "readonly": readonly,
            "supports": supports,
        }
        if closed is not None:
            data["closed"] = closed
    data.setdefault("readonly", not bool(data.get("writable", False)))
    data.setdefault("writable", False)
    # Defensive normalization: no subclass/foreign object may leak into JSON.
    json.dumps(data, allow_nan=False, sort_keys=True)
    return data


def _manifest_schema(root: Path) -> str | None:
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            parse_constant=_reject_constant,
        )
    except (OSError, ValueError, RecursionError) as error:
        raise ValueError(f"corrupt collection manifest: {manifest_path}") from error
    if not isinstance(manifest, dict):
        raise ValueError(f"corrupt collection manifest: {manifest_path}")
    schema = manifest.get("schema")
    if not isinstance(schema, str):
        raise ValueError(f"collection manifest has no schema: {manifest_path}")
    return schema


def open_collection(path, *, readonly: bool = False, **kwargs):
    """Open the right collection handle for ``path``.

    * A local snapshot file opens as :class:`~mycelium.db.MyceliumDB`.
    * A portable ``MYCS1``-``MYCS4`` file opens as a read-only MyceliumDB.
    * A directory with a key-hash shard manifest opens as ``ShardedDB``.
    * A directory with a vector shard manifest opens as ``VectorShardedDB``.
    * A portable shard directory opens as its read-only Python reader.

    A missing path opens a new local database, so ``dim`` is required for it.
    Manifest schemas select only built-in classes; no code is loaded from disk.
    """
    if not isinstance(path, (str, Path)):
        raise TypeError("path must be a string or path-like object")
    target = Path(path)
    if not isinstance(readonly, bool):
        raise ValueError("readonly must be a boolean")

    if target.is_dir():
        schema = _manifest_schema(target)
        if schema is None:
            raise ValueError(
                f"not a mycelium collection directory: {target} (no manifest.json)"
            )
        from .store.sharding import (
            MANIFEST_SCHEMA,
            PORTABLE_MANIFEST_SCHEMA,
            ShardedDB,
        )
        from .vector_shard import (
            VECTOR_DB_SCHEMA,
            VECTOR_PORTABLE_SCHEMA,
            VectorShardedDB,
            VectorShardedRemote,
        )

        if schema == MANIFEST_SCHEMA:
            return ShardedDB(target, readonly=readonly, **kwargs)
        if schema == VECTOR_DB_SCHEMA:
            return VectorShardedDB.open(target, readonly=readonly, **kwargs)
        if schema == PORTABLE_MANIFEST_SCHEMA:
            if kwargs:
                raise ValueError(
                    "portable shard collections do not accept open options"
                )
            return ShardedDB.load_portable(target)
        if schema == VECTOR_PORTABLE_SCHEMA:
            if kwargs:
                raise ValueError(
                    "portable vector shard collections do not accept open options"
                )
            return VectorShardedRemote.open(target)
        raise ValueError(f"unknown collection manifest schema: {schema!r}")

    from .db import MyceliumDB

    if target.is_file():
        with target.open("rb") as handle:
            magic = handle.read(6)
        if magic in _PORTABLE_MAGICS:
            return MyceliumDB.open_portable(target, **kwargs)
        return MyceliumDB.open(target, readonly=readonly, **kwargs)
    if target.exists():
        raise ValueError(f"collection path is not a regular file or directory: {target}")
    return MyceliumDB.open(target, readonly=readonly, **kwargs)
