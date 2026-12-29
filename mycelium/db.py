"""Small durable database facade over the KV, WAL, and snapshot layers.

The facade keeps the public surface narrow: open, put, get, delete, search,
scan, batch and conditional writes, transactions, branches, backups, flush,
portable export/import, and verify. ``readonly=True`` takes a shared lock and
rejects mutation. Index/codec choices still pass through to ``MyceliumKV``, so
D4/E8/IVF/graph lanes can be selected per database.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import secrets
import time
from bisect import bisect_left, bisect_right
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from .changefeed import ChangeFeed
from .filters import compile_where
from .fsutil import fsync_directory, sha256_file
from .jsonutil import clone_payload, validate_payload
from .payload_index import PayloadIndex, canonical
from .portable import (
    PORTABLE_MAGICS as _PORTABLE_MAGICS,
    export_store,
    read_snapshot,
)
from .portable_reader import load_portable
from .search_budget import BudgetedSearch, SearchBudget, SearchExplain
from .search_calibration import SearchCalibration
from .store import Match, MyceliumKV
from .store.l2 import nearest_arrays as _nearest_l2_arrays
from .store.locking import FileLock
from .store.receipt import RESIDUAL_CODECS, lane_block

_UNSET = object()


def _prefix_upper(prefix: str) -> str | None:
    """Return the smallest string above every key that starts with ``prefix``."""
    chars = list(prefix)
    for index in range(len(chars) - 1, -1, -1):
        code = ord(chars[index])
        if code < 0x10FFFF:
            chars[index] = chr(code + 1)
            return "".join(chars[: index + 1])
    return None


def _key_range(
    keys: list[str],
    *,
    prefix: str | None = None,
    start: str | None = None,
    end: str | None = None,
    after: str | None = None,
    before: str | None = None,
    reverse: bool = False,
) -> tuple[int, int]:
    """Return the half-open ascending index range for scan bounds."""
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


class ScanItem(NamedTuple):
    key: str
    payload: Any
    vector: Any | None = None


class ScanPage(NamedTuple):
    items: list[ScanItem]
    next_after: str | None
    has_more: bool


class ScanView:
    """Immutable key/payload view for paginated, snapshot-isolated scans."""

    def __init__(self, keys, payloads, vectors, reverse=False):
        keys = list(keys)
        # Keep ascending keys so page bounds use bisect; ``keys`` still reports
        # the requested scan direction.
        self._keys = list(reversed(keys)) if reverse else keys
        self._payloads = payloads
        self._vectors = vectors
        self._reverse = reverse

    @property
    def keys(self) -> list[str]:
        if self._reverse:
            return list(reversed(self._keys))
        return list(self._keys)

    def page(
        self,
        limit: int = 100,
        after: str | None = None,
        before: str | None = None,
        start: str | None = None,
        end: str | None = None,
    ) -> ScanPage:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        for name, value in (
            ("after", after),
            ("before", before),
            ("start", start),
            ("end", end),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None")
        keys = self._keys
        lo, hi = _key_range(
            keys,
            start=start,
            end=end,
            after=after,
            before=before,
            reverse=self._reverse,
        )
        has_more = hi - lo > limit
        if self._reverse:
            page_keys = list(reversed(keys[max(lo, hi - limit) : hi]))
        else:
            page_keys = keys[lo : min(hi, lo + limit)]
        items = [
            ScanItem(
                key=key,
                payload=copy.deepcopy(self._payloads[key]),
                vector=(
                    self._vectors[key].copy()
                    if self._vectors is not None
                    else None
                ),
            )
            for key in page_keys
        ]
        return ScanPage(
            items=items,
            next_after=page_keys[-1] if has_more and page_keys else None,
            has_more=has_more,
        )


class GetItem(NamedTuple):
    key: str
    vector: Any | None
    payload: Any
    found: bool


class BatchResult(NamedTuple):
    written: int
    deleted: int
    count: int


def _atomic_write_bytes(path: Path, data: bytes, fsync: bool = True) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(temporary, path)
        if fsync:
            fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_compact_codes(codec, keys, codes, chunk: int = 4096) -> None:
    """Decode stored codes in bounded chunks so a corrupt row fails closed."""
    decode_batch = getattr(codec, "decode_batch", None)
    if decode_batch is None:
        return
    for start in range(0, len(codes), chunk):
        window = codes[start : start + chunk]
        try:
            decoded = decode_batch([bytes(code) for code in window])
        except ValueError as error:
            for offset, code in enumerate(window):
                try:
                    decode_batch([bytes(code)])
                except ValueError:
                    raise ValueError(
                        f"compact code for {keys[start + offset]!r} does not decode: "
                        f"{error}"
                    ) from error
            raise
        if not np.all(np.isfinite(decoded)):
            rows = np.flatnonzero(~np.all(np.isfinite(decoded), axis=1))
            index = start + int(rows[0])
            raise ValueError(
                f"compact code for {keys[index]!r} decodes to non-finite values"
            )


def _restore_marker(target: Path) -> Path:
    return target.with_name(f".{target.name}.restore")


def _restore_sibling(target: Path, name) -> Path | None:
    if name is None:
        return None
    reserved = {
        target.name,
        f"{target.name}.wal",
        f".{target.name}.restore",
    }
    if (
        not isinstance(name, str)
        or not name
        or name in {".", ".."}
        or name in reserved
        or Path(name).name != name
    ):
        raise ValueError("restore marker contains an unsafe path")
    return target.parent / name


def _recover_interrupted_install(target: Path) -> bool:
    """Finish or undo an interrupted snapshot install before opening it."""
    marker = _restore_marker(target)
    if not marker.exists():
        return False
    try:
        meta = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(meta, dict) or meta.get("version") != 1:
            raise ValueError("unsupported restore marker")
        new_sha = meta.get("new_sha256")
        if (
            not isinstance(new_sha, str)
            or len(new_sha) != 64
            or any(character not in "0123456789abcdef" for character in new_sha)
        ):
            raise ValueError("restore marker has an invalid target digest")
        saved_target = _restore_sibling(target, meta.get("saved_target"))
        saved_wal = _restore_sibling(target, meta.get("saved_wal"))
        if saved_target is not None and saved_target == saved_wal:
            raise ValueError("restore marker reuses one saved path")
        pid = meta.get("pid")
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise RuntimeError(
            f"cannot recover interrupted restore for {target}: {error}"
        ) from error

    parent = target.parent
    installed = target.exists() and sha256_file(target) == new_sha
    if installed:
        if saved_target is not None:
            saved_target.unlink(missing_ok=True)
        if saved_wal is not None:
            saved_wal.unlink(missing_ok=True)
    else:
        if saved_target is not None:
            if saved_target.exists():
                os.replace(saved_target, target)
            # Otherwise the marker was written before the old target moved;
            # the old target is still in place and must be kept.
        elif target.exists():
            # There was no previous target; an incomplete new file cannot be
            # trusted. Atomic replace means this is only a fail-closed fallback.
            target.unlink(missing_ok=True)
        if saved_wal is not None and saved_wal.exists():
            os.replace(saved_wal, Path(f"{target}.wal"))
    if isinstance(pid, int) and pid > 0:
        (parent / f".{target.name}.tmp-{pid}").unlink(missing_ok=True)
    marker.unlink(missing_ok=True)
    fsync_directory(parent)
    return True


class MyceliumDB:
    """Open or create a persistent Mycelium database."""

    portable = False

    def __init__(
        self,
        path,
        dim: int | None = None,
        readonly: bool = False,
        space=None,
        change_log=None,
        warm_index: bool = False,
        **options,
    ):
        self.path = Path(path)
        self.readonly = readonly
        self._closed = False
        self.change_feed = None
        if options.get("load_vectors") is False and not readonly:
            raise ValueError("load_vectors=False requires readonly=True")
        if _restore_marker(self.path).exists():
            recovery_lock = FileLock(Path(f"{self.path}.lock")).acquire()
            try:
                _recover_interrupted_install(self.path)
            finally:
                recovery_lock.release()
        if readonly and not self.path.exists():
            raise FileNotFoundError(f"database does not exist: {self.path}")
        log_override = options.get("log_path")
        wal_candidate = (
            Path(log_override)
            if log_override is not None
            else self.path.parent / (self.path.name + ".wal")
        )
        had_existing_collection = self.path.exists()
        if not had_existing_collection:
            try:
                had_existing_collection = bool(
                    wal_candidate.exists() and wal_candidate.stat().st_size > 0
                )
            except OSError:
                # If presence cannot be proved, fail safe to treating it as an
                # existing collection: first-compact selection must not rewrite.
                had_existing_collection = True
        self._created_new_collection = not had_existing_collection
        self._lock = FileLock(Path(f"{self.path}.lock")).acquire(shared=readonly)
        try:
            if self.path.exists():
                loaded = MyceliumKV.load(
                    self.path, repair_wal=not readonly, **options
                )
                if dim is not None and dim != loaded.dim:
                    raise ValueError(f"database dimension is {loaded.dim}, not {dim}")
                if space is not None and loaded.space not in (None, space):
                    raise ValueError(
                        f"database space is {loaded.space!r}, not {space!r}; "
                        "vectors from two spaces cannot share one store"
                    )
                if space is not None and loaded.space is None:
                    loaded.space = space
                    loaded.mark_dirty()
                self.store = loaded
            else:
                if dim is None:
                    raise ValueError("dim is required when creating a database")
                defaults = {
                    "compact": dim % 8 == 0,
                    "auto_flush": False,
                    "fsync": True,
                }
                if space is not None:
                    defaults["space"] = space
                defaults.update(options)
                self.store = MyceliumKV(dim, path=self.path, **defaults)
                # A crash before the first snapshot leaves only the WAL; replay
                # it so fsync-acknowledged writes survive the reopen.
                self.store._replay_log()
            self.dim = self.store.dim
            self.space = self.store.space
            self._wal_repair = getattr(self.store, "wal_repair", None)
            self._repair_acknowledged = False
            if warm_index:
                self.warm_index()
            if change_log:
                if isinstance(change_log, ChangeFeed):
                    self.change_feed = change_log
                else:
                    feed_path = (
                        Path(change_log)
                        if not isinstance(change_log, bool)
                        else Path(f"{self.path}.changes")
                    )
                    self.change_feed = ChangeFeed(feed_path)
        except Exception:
            self._lock.release()
            raise

    @classmethod
    def open(cls, path, dim: int | None = None, **options) -> "MyceliumDB":
        return cls(path, dim=dim, **options)

    def warm_index(self) -> dict:
        """Build the configured index and persist it when writable.

        A snapshot that already carries index arrays loads them in ``__init__``;
        this method is for the first writer and for callers that want an explicit
        warm step. It turns the old lazy first-search build into a one-time cost
        that is saved in the next flush.
        """
        self._check_open()
        self.store._ensure_index()
        index = getattr(self.store, "_index", None)
        if index is not None and hasattr(index, "warm"):
            index.warm()
        if not self.readonly and not getattr(self, "portable", False):
            self.store.mark_dirty()
            self.flush()
        return {
            "path": str(self.path),
            "index": self.store.index_name,
            "count": len(self),
            "built": self.store._index is not None,
            "persisted": not self.readonly and not getattr(self, "portable", False),
            "snapshot_bytes": self.path.stat().st_size if self.path.exists() else 0,
        }

    @classmethod
    def open_portable(cls, path, **options) -> "MyceliumDB":
        """Open a portable MYCS1-MYCS4 snapshot plus any delta sidecar read-only.

        Use ``store.save`` to write a local snapshot from the opened handle.
        """
        store = MyceliumKV.from_portable(path, **options)
        database = cls.__new__(cls)
        database.path = Path(path)
        database.store = store
        database.dim = store.dim
        database.space = getattr(store, "space", None)
        database.readonly = True
        database.portable = True
        database._closed = False
        database._lock = None
        database._wal_repair = None
        database._repair_acknowledged = False
        database.change_feed = None
        database._created_new_collection = False
        return database

    @classmethod
    def restore(cls, backup, target, overwrite: bool = False, **options) -> "MyceliumDB":
        """Replace ``target`` with a snapshot backup and return a writable handle.

        The backup is validated before anything at ``target`` changes. A source
        with a non-empty WAL is refused rather than copied stale; flush it
        through a writable handle first. A pre-existing target is refused
        unless ``overwrite`` is set, and the target's WAL is removed so old
        records cannot replay over the backup.
        """
        source = Path(backup)
        if not source.is_file():
            raise FileNotFoundError(f"backup does not exist: {source}")
        source_wal = Path(f"{source}.wal")
        if source_wal.exists() and source_wal.stat().st_size > 0:
            raise RuntimeError(
                f"backup has unflushed WAL records: {source_wal}; "
                "open it writable to flush first"
            )
        with source.open("rb") as handle:
            if handle.read(6) in _PORTABLE_MAGICS:
                raise ValueError(
                    "backup is a portable MYCS snapshot; use MyceliumDB.import_portable"
                )
        try:
            validated = MyceliumKV.load(
                source, repair_wal=False, log=False, auto_flush=False
            )
        except Exception as error:
            raise ValueError(
                f"backup is not a readable Mycelium snapshot: {error}"
            ) from error
        requested = options.get("dim")
        if requested is not None and requested != validated.dim:
            raise ValueError(f"backup dimension is {validated.dim}, not {requested}")
        if options.get("readonly"):
            raise ValueError("restore returns a writable database")

        target_path = Path(target)
        data = source.read_bytes()
        cls._install_snapshot(data, target_path, overwrite)
        return cls(target_path, **options)

    @classmethod
    def import_portable(
        cls, source, target, overwrite: bool = False, **options
    ) -> "MyceliumDB":
        """Create a writable database at ``target`` from a portable snapshot.

        ``MYCS1``, ``MYCS2``, ``MYCS3``, and ``MYCS4`` sources are accepted.
        Keys, payloads, codes, and decoded vectors are preserved. Bad checksums
        and bad delta journals fail closed before the target is touched.
        """
        source_path = Path(source)
        if not source_path.is_file():
            raise FileNotFoundError(f"portable snapshot does not exist: {source_path}")
        try:
            snapshot = load_portable(source_path)
        except ValueError:
            raise
        except Exception as error:
            raise ValueError(f"portable snapshot is not readable: {error}") from error
        requested = options.get("dim")
        if requested is not None and requested != snapshot.dim:
            raise ValueError(
                f"portable snapshot dimension is {snapshot.dim}, not {requested}"
            )
        if options.get("readonly"):
            raise ValueError("import_portable returns a writable database")

        target_path = Path(target)
        if target_path.exists() and not overwrite:
            raise FileExistsError(f"target database already exists: {target_path}")

        store = snapshot.to_store()
        codec = snapshot.codec
        store.compact_codec = codec.codec_id
        if codec.codec_id in RESIDUAL_CODECS:
            store.compact_bits = codec.base_bits
            store.residual_bits = codec.residual_bits
        elif codec.codec_id in {"packed-e8", "packed-d4"}:
            store.compact_bits = codec.bits
        store.fsync = True

        target_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = target_path.with_name(
            f".{target_path.name}.import-{os.getpid()}"
        )
        try:
            store.save(temporary)
            data = temporary.read_bytes()
        finally:
            temporary.unlink(missing_ok=True)
        cls._install_snapshot(data, target_path, overwrite)
        return cls(target_path, **options)

    @staticmethod
    def _install_snapshot(data: bytes, target: Path, overwrite: bool) -> None:
        target = Path(target)
        lock = FileLock(Path(f"{target}.lock")).acquire()
        try:
            _recover_interrupted_install(target)
            if target.exists() and not overwrite:
                raise FileExistsError(f"target database already exists: {target}")
            parent = target.parent
            parent.mkdir(parents=True, exist_ok=True)
            wal = Path(f"{target}.wal")
            had_target = target.exists()
            had_wal = wal.exists()
            pid = os.getpid()
            token = secrets.token_hex(4)
            saved_target_name = (
                f".{target.name}.target-restore-{pid}-{token}"
                if had_target
                else None
            )
            saved_wal_name = (
                f".{target.name}.wal-restore-{pid}-{token}" if had_wal else None
            )
            saved_target = (
                parent / saved_target_name if saved_target_name else None
            )
            saved_wal = parent / saved_wal_name if saved_wal_name else None
            marker = _restore_marker(target)
            meta = {
                "version": 1,
                "target": target.name,
                "new_sha256": _sha256_bytes(data),
                "saved_target": saved_target_name,
                "saved_wal": saved_wal_name,
                "pid": pid,
            }
            # The marker is durable before either old file moves. Recovery on
            # open can then tell a completed replace from an interrupted one.
            _atomic_write_bytes(
                marker,
                json.dumps(meta, sort_keys=True, separators=(",", ":")).encode(
                    "utf-8"
                ),
                fsync=True,
            )
            try:
                if saved_target is not None:
                    os.replace(target, saved_target)
                if saved_wal is not None:
                    os.replace(wal, saved_wal)
                fsync_directory(parent)
                _atomic_write_bytes(target, data)
            except BaseException:
                try:
                    if saved_target is not None and saved_target.exists():
                        os.replace(saved_target, target)
                    if saved_wal is not None and saved_wal.exists():
                        os.replace(saved_wal, wal)
                    marker.unlink(missing_ok=True)
                    fsync_directory(parent)
                except OSError:
                    # Leave the marker for _recover_interrupted_install on the
                    # next open rather than hiding a failed rollback.
                    pass
                raise
            if saved_target is not None:
                saved_target.unlink(missing_ok=True)
            if saved_wal is not None:
                saved_wal.unlink(missing_ok=True)
            fsync_directory(parent)
            marker.unlink(missing_ok=True)
            fsync_directory(parent)
        finally:
            lock.release()

    def _pending_wal(self) -> bool:
        log_path = getattr(self.store, "log_path", None)
        return bool(
            log_path is not None
            and log_path.exists()
            and log_path.stat().st_size > 0
        )

    def _wal_state(self) -> dict:
        repaired = getattr(self, "_wal_repair", None)
        return {
            "path": str(self.store.log_path) if self.store.log_path else None,
            "pending": False
            if getattr(self, "portable", False)
            else self._pending_wal(),
            "repaired": dict(repaired) if repaired else None,
            "acknowledged": bool(getattr(self, "_repair_acknowledged", False)),
        }

    def acknowledge_repair(self) -> dict | None:
        """Accept a WAL repair from open; ``verify()`` returns ``ok`` again.

        Returns the repair report, or ``None`` when this handle did not truncate
        a log. The truncation itself is never undone.
        """
        self._check_open()
        repaired = getattr(self, "_wal_repair", None)
        if repaired is not None:
            self._repair_acknowledged = True
        return dict(repaired) if repaired else None

    acknowledgeRepair = acknowledge_repair

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("database is closed")

    def _check_writable(self) -> None:
        self._check_open()
        if self.readonly:
            raise PermissionError("database is read-only")

    def __enter__(self) -> "MyceliumDB":
        self._check_open()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __len__(self) -> int:
        self._check_open()
        return len(self.store)

    def __contains__(self, key: str) -> bool:
        self._check_open()
        return key in self.store

    def key_checker(self):
        """Return a ``key -> bool`` check for one write batch.

        A batch resolves the key mapping once instead of paying the open-state
        check and the method chain for every row.
        """
        self._check_open()
        return self.store.key_membership().__contains__

    def __iter__(self):
        self._check_open()
        return iter(self.store.keys())

    def __getitem__(self, key: str):
        return self.get(key)

    def keys(self) -> list[str]:
        self._check_open()
        return self.store.keys()

    def items(self):
        self._check_open()
        return self.store.items()

    def transaction(self):
        from .transactions import Transaction

        self.store._compact_deleted()
        return Transaction(self)

    def backup_store(self, root=None):
        from .backup import BackupStore

        return BackupStore.for_db(self, root)

    def _record_change(self, operations):
        if self.change_feed is not None:
            self.change_feed.append(operations)

    def _check_change_keys(self, keys) -> None:
        """Reject empty keys before a write when a change feed is attached.

        The feed requires non-empty keys, so validate first: a feed error after
        the store mutation would leave the database changed by a failed call.
        """
        if self.change_feed is None:
            return
        for position, key in enumerate(keys):
            if isinstance(key, str) and not key:
                raise ValueError(
                    f"operation {position} needs a non-empty string key"
                )

    def put(self, key: str, vector=None, payload=None) -> "MyceliumDB":
        self._check_writable()
        self._check_change_keys((key,))
        if vector is None:
            vector = np.zeros(self.dim, dtype=float)
        self.store.put(key, vector, payload)
        self._record_change([{"op": "put", "key": key, "vector": vector, "payload": payload}])
        return self

    def put_many(self, keys, vectors=None, payloads=None, changed=None) -> "MyceliumDB":
        """Write many keys; ``changed`` names the payload fields the caller set.

        The hint only speeds the payload index up (it skips the per-row diff of
        untouched fields); a store that cannot honour it keeps the full diff.
        """
        self._check_writable()
        keys = list(keys)
        self._check_change_keys(keys)
        if vectors is None:
            vectors = [np.zeros(self.dim, dtype=float) for _ in keys]
        elif not isinstance(vectors, np.ndarray):
            vectors = list(vectors)
        payloads = [None] * len(keys) if payloads is None else list(payloads)
        if changed is not None and not getattr(
            self.store, "accepts_changed_fields", False
        ):
            changed = None
        if changed is None:
            self.store.put_many(keys, vectors, payloads)
        else:
            self.store.put_many(keys, vectors, payloads, changed=changed)
        if self.change_feed is not None:
            self._record_change(
                [
                    {
                        "op": "put",
                        "key": key,
                        "vector": vector,
                        "payload": payload,
                    }
                    for key, vector, payload in zip(keys, vectors, payloads)
                ]
            )
        return self

    def write_batch(self, operations) -> BatchResult:
        """Apply put/delete operations as one atomic WAL frame."""
        return self._apply_batch(self.store.write_batch, operations)

    def _write_batch_owned(self, operations) -> BatchResult:
        """Commit a transaction batch whose vectors and payloads are owned."""
        return self._apply_batch(self.store._write_batch_owned, operations)

    def _commit_puts_owned(self, rows) -> BatchResult:
        """Commit owned put rows in one WAL frame.

        A row is ``(key, vector, payload)`` or ``(key, vector, payload, changed)``
        where ``changed`` names the payload fields the caller assigned.
        """
        self._check_writable()
        rows = list(rows)
        self._check_change_keys(
            row[0]
            for row in rows
            if isinstance(row, tuple) and row and isinstance(row[0], str)
        )
        result = self.store._write_put_rows(rows)
        if self.change_feed is not None:
            self._record_change(
                [
                    {
                        "op": "put",
                        "key": row[0],
                        "vector": row[1],
                        "payload": row[2],
                    }
                    for row in rows
                ]
            )
        return BatchResult(
            written=result["written"],
            deleted=result["deleted"],
            count=result["count"],
        )

    def _commit_staged_puts(self, staged) -> BatchResult:
        """Commit a transaction's all-put staged mapping in one WAL frame.

        Passes the mapping through directly so a bulk load does not build a
        second list of row tuples before the store validates and applies it.
        """
        self._check_writable()
        self._check_change_keys(staged.keys())
        writer = getattr(self.store, "_write_staged_puts", None)
        if writer is None:
            rows = [
                (
                    (key, operation[1], operation[2])
                    if len(operation) == 3
                    else (key, operation[1], operation[2], operation[3])
                )
                for key, operation in staged.items()
            ]
            result = self.store._write_put_rows(rows)
        else:
            result = writer(staged)
        if self.change_feed is not None:
            self._record_change(
                [
                    {
                        "op": "put",
                        "key": key,
                        "vector": operation[1],
                        "payload": operation[2],
                    }
                    for key, operation in staged.items()
                ]
            )
        return BatchResult(
            written=result["written"],
            deleted=result["deleted"],
            count=result["count"],
        )

    def _apply_batch(self, writer, operations) -> BatchResult:
        self._check_writable()
        operations = list(operations)
        if self.change_feed is None:
            record_operations = operations
        else:
            record_operations = []
            for position, operation in enumerate(operations):
                if not isinstance(operation, Mapping):
                    record_operations.append(operation)
                    continue
                name = operation.get("op")
                if name in ("put", "delete"):
                    key = operation.get("key")
                    if isinstance(key, str) and not key:
                        raise ValueError(
                            f"operation {position} needs a non-empty string key"
                        )
                if name == "put":
                    item = dict(operation)
                    if item.get("vector") is None:
                        # The store writes zeros for an omitted vector; record
                        # the effective value so the feed can encode it.
                        item["vector"] = np.zeros(self.dim, dtype=float)
                    record_operations.append(item)
                else:
                    record_operations.append(operation)
        result = writer(operations)
        self._record_change(record_operations)
        return BatchResult(
            written=result["written"], deleted=result["deleted"], count=result["count"]
        )

    def get(self, key: str):
        self._check_open()
        return self.store.get(key)

    def _get_ref(self, key: str):
        """Internal read-only point; payload is a reference, not a copy.

        Callers must not mutate or expose the returned payload. Public
        ``get()`` still clones the payload at the boundary.
        """
        self._check_open()
        reader = getattr(self.store, "_get_ref", None)
        if reader is not None:
            return reader(key)
        return self.store.get(key)

    def _payload_ref(self, key: str):
        """Internal read-only payload; no vector copy. Callers must not mutate."""
        self._check_open()
        reader = getattr(self.store, "_payload_ref", None)
        if reader is not None:
            return reader(key)
        _vector, payload = self.store.get(key)
        return payload

    def try_get(self, key: str):
        """Return ``(vector, payload)``, or ``None`` when the key is absent.

        ``get`` keeps raising ``KeyError`` because protocol layers map it to
        a 404 or an exit code; a caller that treats a miss as a normal answer
        uses this door instead.
        """
        self._check_open()
        try:
            return self.get(key)
        except KeyError:
            return None

    def get_many(self, keys) -> list[GetItem]:
        """Read keys in input order, preserving duplicates and misses."""
        return self._get_many(keys, owned=True)

    def _get_many_refs(self, keys) -> list[GetItem]:
        """Internal read-only batch; payloads are references, not copies.

        Callers must not mutate or expose returned payloads. Public
        ``get_many()`` still clones each payload at the boundary.
        """
        return self._get_many(keys, owned=False)

    def _payload_refs(self, keys) -> list:
        """Internal read-only batch of payload references, in key order.

        Skips the vector copies ``_get_many_refs`` makes; a projection that
        reads only payload columns does not need them. Callers must not mutate
        or expose the returned payloads. A missing key reports ``None``.
        """
        self._check_open()
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        key_list = list(keys)
        reader = getattr(self.store, "_payload_refs", None)
        if reader is not None:
            return reader(key_list)
        return [
            item.payload if item.found else None
            for item in self._get_many(key_list, owned=False)
        ]

    def _get_many(self, keys, *, owned: bool) -> list[GetItem]:
        self._check_open()
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        key_list = list(keys)
        if any(not isinstance(key, str) for key in key_list):
            raise TypeError("keys must be strings")
        if owned:
            records = self.store.get_many(key_list)
        else:
            reader = getattr(self.store, "_get_many_refs", None)
            records = (
                reader(key_list)
                if reader is not None
                else self.store.get_many(key_list)
            )
        items = []
        for key, record in zip(key_list, records):
            if record is None:
                items.append(GetItem(key=key, vector=None, payload=None, found=False))
            else:
                items.append(
                    GetItem(
                        key=key,
                        vector=record[0],
                        payload=record[1],
                        found=True,
                    )
                )
        return items

    def update(
        self,
        key: str,
        *,
        vector=_UNSET,
        payload=_UNSET,
        merge_payload=_UNSET,
        create: bool = False,
    ) -> bool:
        """Replace or shallow-merge a record, optionally creating it."""
        self._check_writable()
        if payload is not _UNSET and merge_payload is not _UNSET:
            raise ValueError("update accepts payload or merge_payload, not both")
        if vector is _UNSET and payload is _UNSET and merge_payload is not _UNSET:
            return self._merge_only(key, merge_payload, create)
        if vector is _UNSET and payload is _UNSET:
            raise ValueError("update needs a vector, payload, or merge_payload")
        if merge_payload is not _UNSET and not isinstance(merge_payload, Mapping):
            raise TypeError("merge_payload must be an object")
        exists = key in self.store
        if not exists:
            if not create:
                return False
            if vector is _UNSET:
                raise ValueError("creating an update needs a vector")
            initial = dict(merge_payload) if merge_payload is not _UNSET else (
                None if payload is _UNSET else payload
            )
            self.put(key, vector, initial)
            return True
        current_vector, current_payload = self.store.get(key)
        next_vector = current_vector if vector is _UNSET else vector
        if merge_payload is not _UNSET:
            if not isinstance(current_payload, Mapping):
                raise TypeError("cannot merge payload into a non-object payload")
            next_payload = dict(current_payload)
            next_payload.update(merge_payload)
        elif payload is not _UNSET:
            next_payload = payload
        else:
            next_payload = current_payload
        self.put(key, next_vector, next_payload)
        return True

    def _merge_only(self, key: str, merge_payload, create: bool) -> bool:
        if not isinstance(merge_payload, Mapping):
            raise TypeError("merge_payload must be an object")
        if key not in self.store:
            if not create:
                return False
            raise ValueError("creating an update needs a vector")
        current_vector, current_payload = self.store.get(key)
        if not isinstance(current_payload, Mapping):
            raise TypeError("cannot merge payload into a non-object payload")
        next_payload = dict(current_payload)
        next_payload.update(merge_payload)
        self.put(key, current_vector, next_payload)
        return True

    def compare_and_set(
        self,
        key: str,
        vector,
        payload=None,
        *,
        expected_payload=_UNSET,
        expected_vector=_UNSET,
        create: bool = False,
    ) -> bool:
        """Write only when the current record matches the expected state."""
        self._check_writable()
        exists = key in self.store
        if not exists:
            if not create or expected_payload is not _UNSET or expected_vector is not _UNSET:
                return False
            self.put(key, vector, payload)
            return True
        if expected_payload is _UNSET and expected_vector is _UNSET:
            return False
        current_vector, current_payload = self.store.get(key)
        if expected_payload is not _UNSET and canonical(current_payload) != canonical(
            expected_payload
        ):
            return False
        if expected_vector is not _UNSET and not np.array_equal(
            current_vector, np.asarray(expected_vector, dtype=float)
        ):
            return False
        self.put(key, vector, payload)
        return True

    def delete_if(
        self,
        key: str,
        *,
        expected_payload=_UNSET,
        expected_vector=_UNSET,
    ) -> bool:
        """Delete only when the current record matches the expected state."""
        self._check_writable()
        if key not in self.store:
            return False
        if expected_payload is _UNSET and expected_vector is _UNSET:
            return False
        current_vector, current_payload = self.store.get(key)
        if expected_payload is not _UNSET and canonical(current_payload) != canonical(
            expected_payload
        ):
            return False
        if expected_vector is not _UNSET and not np.array_equal(
            current_vector, np.asarray(expected_vector, dtype=float)
        ):
            return False
        self.delete(key)
        return True

    def delete(self, key: str) -> "MyceliumDB":
        self._check_writable()
        self._check_change_keys((key,))
        self.store.delete(key)
        self._record_change([{"op": "delete", "key": key}])
        return self

    def delete_many(self, keys) -> int:
        self._check_writable()
        if isinstance(keys, (str, bytes)):
            raise TypeError("keys must be an iterable of strings")
        keys = list(keys)
        self._check_change_keys(keys)
        deleted = self.store.delete_many(keys)
        if self.change_feed is not None:
            self._record_change(
                [{"op": "delete", "key": key} for key in keys]
            )
        return deleted

    def delete_prefix(self, prefix: str, *, limit: int | None = None) -> int:
        """Delete keys starting with ``prefix`` in key order."""
        self._check_writable()
        if not isinstance(prefix, str):
            raise TypeError("prefix must be a string")
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise TypeError("limit must be an integer")
            if limit <= 0:
                raise ValueError("limit must be positive")
        keys = sorted(key for key in self.store.keys() if key.startswith(prefix))
        if limit is not None:
            keys = keys[:limit]
        return self.delete_many(keys)

    def clear(self) -> int:
        return self.delete_prefix("")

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
        """Count records, optionally within a key range and/or payload filter."""
        self._check_open()
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
            ("start", start),
            ("end", end),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None")
        predicate = compile_where(where)
        bounded = any(
            value is not None for value in (prefix, after, before, start, end)
        )
        if not bounded:
            if predicate is None:
                return len(self)
            exact_count = self.store.payload_exact_count(where)
            if exact_count is not None:
                return exact_count
            candidate_keys, exact = self.store.payload_plan(where)
            if exact is not None:
                return len(exact)
            if candidate_keys is not None:
                return sum(
                    1
                    for key in candidate_keys
                    if predicate(self.store._payload_ref(key))
                )
            return sum(
                1
                for _, payload in self.store._iter_payload_refs()
                if predicate(payload)
            )
        ascending = self.store.ordered_keys()
        lo, hi = _key_range(
            ascending,
            prefix=prefix,
            start=start,
            end=end,
            after=after,
            before=before,
        )
        if predicate is None:
            return hi - lo
        if lo == hi:
            return 0
        exact_count = self.store.payload_exact_count(where)
        if exact_count is not None:
            if lo == 0 and hi == len(ascending):
                return exact_count
            if exact_count == 0:
                return 0
            if (hi - lo) * 8 <= exact_count:
                return sum(
                    1
                    for index in range(lo, hi)
                    if predicate(self.store._payload_ref(ascending[index]))
                )
            low = ascending[lo]
            high = ascending[hi] if hi < len(ascending) else None
            counted = self.store.payload_exact_count_in_range(
                where, low, high
            )
            if counted is not None:
                return counted
        if hi - lo <= 1024 or (hi - lo) * 4 <= len(ascending):
            return sum(
                1
                for index in range(lo, hi)
                if predicate(self.store._payload_ref(ascending[index]))
            )
        low = ascending[lo]
        high = ascending[hi] if hi < len(ascending) else None
        counted = self.store.payload_exact_count_in_range(where, low, high)
        if counted is not None:
            return counted
        candidate_keys, exact = self.store.payload_plan(where)

        def in_range(key):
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
        if candidate_keys is not None:
            if len(candidate_keys) * 4 < hi - lo:
                return sum(
                    1
                    for key in candidate_keys
                    if in_range(key)
                    and predicate(self.store._payload_ref(key))
                )
            return sum(
                1
                for index in range(lo, hi)
                if (key := ascending[index]) in candidate_keys
                and predicate(self.store._payload_ref(key))
            )
        return sum(
            1
            for index in range(lo, hi)
            if predicate(self.store._payload_ref(ascending[index]))
        )

    def update_where(self, where, *, payload=_UNSET, merge_payload=_UNSET) -> int:
        """Replace or shallow-merge payloads on matching records."""
        self._check_writable()
        if where is None:
            raise ValueError("update_where needs a filter")
        if payload is not _UNSET and merge_payload is not _UNSET:
            raise ValueError("update_where accepts payload or merge_payload, not both")
        if payload is _UNSET and merge_payload is _UNSET:
            raise ValueError("update_where needs payload or merge_payload")
        if merge_payload is not _UNSET and not isinstance(merge_payload, Mapping):
            raise TypeError("merge_payload must be an object")
        predicate = compile_where(where)
        keys = sorted(self._matching_keys(where, predicate))
        operations = self._payload_update_operations(keys, payload, merge_payload)
        if not operations:
            return 0
        self.write_batch(operations)
        return len(operations)

    def _payload_update_operations(self, keys, payload, merge_payload):
        operations = []
        for key in keys:
            vector = self.store._vector_ref(key)
            current = self.store._payload_ref(key)
            if merge_payload is not _UNSET:
                if not isinstance(current, Mapping):
                    raise TypeError("cannot merge payload into a non-object payload")
                next_payload = dict(current)
                next_payload.update(merge_payload)
            else:
                next_payload = payload
            operations.append(
                {
                    "op": "put",
                    "key": key,
                    "vector": vector,
                    "payload": next_payload,
                }
            )
        return operations

    def update_range(
        self, start=None, end=None, *, payload=_UNSET, merge_payload=_UNSET
    ) -> int:
        """Replace or shallow-merge payloads for keys in ``[start, end)``."""
        self._check_writable()
        if start is None and end is None:
            raise ValueError("update_range needs start or end")
        if start is not None and not isinstance(start, str):
            raise ValueError("start must be a string or None")
        if end is not None and not isinstance(end, str):
            raise ValueError("end must be a string or None")
        if payload is not _UNSET and merge_payload is not _UNSET:
            raise ValueError("update_range accepts payload or merge_payload, not both")
        if payload is _UNSET and merge_payload is _UNSET:
            raise ValueError("update_range needs payload or merge_payload")
        if merge_payload is not _UNSET and not isinstance(merge_payload, Mapping):
            raise TypeError("merge_payload must be an object")
        ascending = self.store.ordered_keys()
        lo, hi = _key_range(ascending, start=start, end=end)
        keys = ascending[lo:hi]
        operations = self._payload_update_operations(keys, payload, merge_payload)
        if not operations:
            return 0
        self.write_batch(operations)
        return len(operations)

    def delete_range(self, start=None, end=None) -> int:
        """Delete keys in ``[start, end)``; either bound may be omitted."""
        self._check_writable()
        if start is None and end is None:
            raise ValueError("delete_range needs start or end; use clear() for all")
        if start is not None and not isinstance(start, str):
            raise ValueError("start must be a string or None")
        if end is not None and not isinstance(end, str):
            raise ValueError("end must be a string or None")
        ascending = self.store.ordered_keys()
        lo, hi = _key_range(ascending, start=start, end=end)
        keys = ascending[lo:hi]
        if not keys:
            return 0
        return self.delete_many(keys)

    def _matching_keys(self, where, predicate) -> list[str] | set[str]:
        candidate_keys, exact = self.store.payload_plan(where)
        if exact is not None:
            return exact
        if candidate_keys is None:
            return [
                key
                for key, payload in self.store._iter_payload_refs()
                if predicate(payload)
            ]
        return [
            key
            for key in candidate_keys
            if predicate(self.store._payload_ref(key))
        ]

    def delete_where(self, where) -> int:
        """Delete records matching a payload filter through one WAL frame."""
        self._check_writable()
        if where is None:
            raise ValueError("delete_where needs a filter; use clear() to delete all")
        predicate = compile_where(where)
        keys = sorted(self._matching_keys(where, predicate))
        if not keys:
            return 0
        return self.delete_many(keys)

    def plan_filter(self, where) -> dict:
        """Describe whether ``where`` can use the payload index."""
        if where is None:
            return {"mode": "scan", "indexed": False, "candidate_count": len(self)}
        compile_where(where)
        candidate_keys = self.store.payload_candidates(where)
        if candidate_keys is None:
            return {"mode": "scan", "indexed": False, "candidate_count": len(self)}
        return {
            "mode": "index",
            "indexed": True,
            "candidate_count": len(candidate_keys),
        }

    def build_payload_index(self) -> dict:
        """Build the payload index and persist it when writable."""
        self._check_open()
        info = self.store.build_payload_index()
        persisted = not self.readonly and not getattr(self, "portable", False)
        if persisted:
            self.flush()
        return {
            "path": str(self.path),
            **info,
            "persisted": persisted,
            "snapshot_bytes": self.path.stat().st_size
            if self.path.exists()
            else 0,
        }

    def payload_field_kinds(self, field):
        """Return the value kinds (number/string/bool/null) of one payload field."""
        self._check_open()
        return self.store.payload_field_kinds(field)

    def payload_index_stats(self) -> dict:
        self._check_open()
        return self.store.payload_index_stats()

    def search(self, vector, k: int = 10, where=None, source=None, **kwargs) -> list[Match]:
        return self._search(
            vector, k=k, where=where, source=source, owned=True, **kwargs
        )

    def _search_refs(
        self, vector, k: int = 10, where=None, source=None, **kwargs
    ) -> list[Match]:
        """Internal read-only search; payloads are references, not copies."""
        return self._search(
            vector, k=k, where=where, source=source, owned=False, **kwargs
        )

    def _search(
        self,
        vector,
        k: int,
        where,
        source,
        *,
        owned: bool,
        **kwargs,
    ) -> list[Match]:
        self._check_open()
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        if source not in (None, "vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")
        predicate = compile_where(where)
        if source == "codes":
            return self._search_codes(vector, k, predicate, owned=owned)
        nearest = (
            self.store.nearest
            if owned
            else getattr(self.store, "_nearest_refs", self.store.nearest)
        )
        if predicate is None:
            return nearest(vector, k=k, **kwargs)
        if not len(self):
            return []
        matching_keys = self._matching_keys(where, predicate)
        if not matching_keys:
            return []
        return nearest(vector, k=k, keys=matching_keys, **kwargs)

    def search_batch(self, vectors, k: int = 10, **kwargs) -> list[list[Match]]:
        """Search several vectors against the same warmed index."""
        return self._search_batch(vectors, k=k, owned=True, **kwargs)

    def _search_batch_refs(
        self, vectors, k: int = 10, **kwargs
    ) -> list[list[Match]]:
        """Internal batch search; payloads are references, not copies."""
        return self._search_batch(vectors, k=k, owned=False, **kwargs)

    def _search_batch(
        self, vectors, k: int, *, owned: bool, **kwargs
    ) -> list[list[Match]]:
        self._check_open()
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        where = kwargs.pop("where", None)
        source = kwargs.pop("source", None)
        nearest_batch = (
            self.store.nearest_batch
            if owned
            else getattr(
                self.store, "_nearest_batch_refs", self.store.nearest_batch
            )
        )
        if where is None and source is None:
            return nearest_batch(vectors, k=k, **kwargs)
        queries = list(vectors)
        if not queries:
            return []
        if source not in (None, "vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")
        if source == "codes" or where is None:
            search = self.search if owned else self._search_refs
            return [
                search(vector, k=k, where=where, source=source, **kwargs)
                for vector in queries
            ]
        predicate = compile_where(where)
        if predicate is None:
            return nearest_batch(queries, k=k, **kwargs)
        if not len(self):
            return [[] for _ in queries]
        row_ids = getattr(self.store, "_exact_payload_row_ids", None)
        nearest_ids = getattr(self.store, "_nearest_batch_ids", None)
        if not kwargs and row_ids is not None and nearest_ids is not None:
            exact_ids = row_ids(where)
            if exact_ids is not None:
                if not len(exact_ids):
                    return [[] for _ in queries]
                return nearest_ids(
                    queries, k, exact_ids, owned=owned
                )
        matching_keys = self._matching_keys(where, predicate)
        if not matching_keys:
            return [[] for _ in queries]
        if not owned:
            nearest_keys = getattr(self.store, "_nearest_batch_keys", None)
            if nearest_keys is not None:
                return nearest_keys(
                    queries,
                    k,
                    matching_keys,
                    owned=False,
                    unique_keys=True,
                    **kwargs,
                )
        return self.store.nearest_batch_keys(
            queries, k, matching_keys, **kwargs
        )

    def search_with_budget(
        self,
        vector,
        k: int = 10,
        where=None,
        budget=None,
        source: str | None = None,
        calibration=None,
        **kwargs,
    ) -> BudgetedSearch:
        """Search with explicit budgets and return the matches plus a plan record.

        Explicit budgets are requests. The result says which ones were met and
        whether the planner had to fall back to a full scan or a different
        candidate count. Recall is ``None`` when the path is approximate and no
        calibration is available.

        ``calibration`` may be a :class:`SearchCalibration` or a receipt path.
        When the budget asks for recall and does not pin ``nprobe`` or
        ``max_candidates``, the planner selects the lowest-p99 measured fixed
        plan that meets the request. Without a recall target it selects the
        lowest-latency measured fixed plan under the p99 and byte limits. The
        reported recall is measured evidence, not a guarantee.
        """
        return self._search_with_budget(
            vector,
            k=k,
            where=where,
            budget=budget,
            source=source,
            calibration=calibration,
            owned=True,
            **kwargs,
        )

    def _search_with_budget_refs(
        self,
        vector,
        k: int = 10,
        where=None,
        budget=None,
        source: str | None = None,
        calibration=None,
        **kwargs,
    ) -> BudgetedSearch:
        """Internal budgeted search; payloads are references, not copies."""
        return self._search_with_budget(
            vector,
            k=k,
            where=where,
            budget=budget,
            source=source,
            calibration=calibration,
            owned=False,
            **kwargs,
        )

    def _search_with_budget(
        self,
        vector,
        k: int,
        where,
        budget,
        source,
        calibration,
        *,
        owned: bool,
        **kwargs,
    ) -> BudgetedSearch:
        self._check_open()
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            raise ValueError("k must be a positive integer")
        self.store._ensure_index()
        budget = SearchBudget.from_dict(budget) if budget is not None else SearchBudget()
        source = budget.source or source or self.scanned
        if source not in ("vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")
        index = self.store.index_name
        candidate_count = (
            self.store.payload_candidate_count(where)
            if where is not None
            else None
        )
        keys_path = where is not None and candidate_count is not None
        supports_candidates = (
            index in {"d4pq", "e8pq", "ivf", "e8ivf"}
            and not keys_path
            and source != "codes"
        )
        supports_nprobe = (
            index in {"ivf", "e8ivf"} and not keys_path and source != "codes"
        )
        candidates = (
            len(self)
            if source == "codes" or where is None or candidate_count is None
            else candidate_count
        )
        per_candidate = self._search_bytes_per_candidate(source)
        call_kwargs = dict(kwargs)
        fallback = None
        calibration_plan = None
        byte_cap = (
            budget.bytes_budget // per_candidate
            if budget.bytes_budget is not None and per_candidate
            else None
        )

        if calibration is not None:
            if not isinstance(calibration, SearchCalibration):
                calibration = SearchCalibration.from_receipt(calibration)
            calibration.validate_for(index, self.dim)
            if (
                budget.nprobe is None
                and budget.max_candidates is None
                and "nprobe" not in kwargs
                and "candidates" not in kwargs
                and supports_candidates
                and supports_nprobe
            ):
                calibration_plan = calibration.choose(
                    recall_target=budget.recall_target,
                    p99_budget_ms=budget.latency_budget_ms,
                    max_candidates=byte_cap if byte_cap and byte_cap > 0 else None,
                )
                if calibration_plan is None:
                    fallback = "calibration_no_plan"
                else:
                    call_kwargs["nprobe"] = calibration_plan.nprobe
                    call_kwargs["candidates"] = calibration_plan.candidates
                    candidates = min(candidates, calibration_plan.candidates)

        if budget.nprobe is not None:
            if supports_nprobe:
                call_kwargs["nprobe"] = budget.nprobe
            else:
                fallback = "nprobe_not_supported"
        if budget.max_candidates is not None:
            if supports_candidates:
                candidates = min(candidates, budget.max_candidates)
                call_kwargs["candidates"] = budget.max_candidates
            else:
                fallback = fallback or "candidates_not_supported"
        if budget.bytes_budget is not None and per_candidate:
            max_by_bytes = byte_cap
            if max_by_bytes < candidates:
                if supports_candidates and max_by_bytes > 0:
                    candidates = max_by_bytes
                    call_kwargs["candidates"] = max_by_bytes
                    fallback = fallback or "candidates_reduced"
                    if (
                        calibration_plan is not None
                        and candidates < calibration_plan.candidates
                    ):
                        calibration_plan = None
                else:
                    fallback = fallback or "bytes_budget_exceeded"
        start = time.perf_counter()
        if owned:
            matches = self.search(
                vector, k=k, where=where, source=source, **call_kwargs
            )
        else:
            matches = self._search_refs(
                vector, k=k, where=where, source=source, **call_kwargs
            )
        latency_ms = (time.perf_counter() - start) * 1000.0
        bytes_read = candidates * per_candidate
        bytes_ok = budget.bytes_budget is None or bytes_read <= budget.bytes_budget
        latency_ok = (
            budget.latency_budget_ms is None
            or latency_ms <= budget.latency_budget_ms
        )
        if not bytes_ok:
            fallback = fallback or "bytes_budget_exceeded"
        if not latency_ok:
            fallback = fallback or "latency_budget_exceeded"
        effective_nprobe = (
            call_kwargs.get("nprobe") if supports_nprobe else None
        )
        estimated_recall = 1.0 if source == "vectors" and index == "flat" else None
        if calibration_plan is not None:
            estimated_recall = calibration_plan.recall_at_10
        recall_met = (
            None
            if budget.recall_target is None or estimated_recall is None
            else estimated_recall >= budget.recall_target
        )
        budget_met = bytes_ok and latency_ok and recall_met is not False
        if fallback in (
            "nprobe_not_supported",
            "candidates_not_supported",
            "calibration_no_plan",
        ):
            budget_met = False
        lane = self.lane
        explain = SearchExplain(
            lane=lane["lane_id"] if lane else None,
            index=index,
            source=source,
            candidates=candidates,
            nprobe=effective_nprobe,
            shards=1,
            bytes_read=bytes_read,
            bytes_estimated=True,
            latency_ms=latency_ms,
            recall_target=budget.recall_target,
            estimated_recall=estimated_recall,
            recall_target_met=recall_met,
            budget_met=budget_met,
            fallback=fallback,
        )
        return BudgetedSearch(tuple(matches), explain)

    def _search_candidate_count(self, where) -> int:
        if not len(self):
            return 0
        if where is None:
            return len(self)
        candidate_count = self.store.payload_candidate_count(where)
        return len(self) if candidate_count is None else candidate_count

    def _search_bytes_per_candidate(self, source: str) -> int:
        if source == "codes":
            codec = self.store._codec
            return int(codec.nbytes) if codec is not None else 0
        return self.dim * 8

    def _search_codes(
        self, vector, k: int, predicate, *, owned: bool = True
    ) -> list[Match]:
        """Rank the decoded codes themselves, as a reader of the file would.

        A writable compact store keeps the original vectors and the ``flat``
        index scans those, so its recall is exact and says nothing about the
        lane. This path answers what a ``MYCS3`` reader answers.
        """
        if not self.store.compact:
            raise ValueError("source='codes' needs a compact database")
        self.store._compact_deleted()
        codes = self.store._codes or []
        if len(codes) != len(self) or any(code is None for code in codes):
            raise ValueError("source='codes' needs one code per record; flush first")
        codec = self.store._codec
        if codec is None:
            raise ValueError("source='codes' needs a fitted codec; flush first")
        query = np.asarray(vector, dtype=float).reshape(-1)
        if query.shape != (self.dim,):
            raise ValueError(f"expected a {self.dim}-vector")
        decoded, norms = self.store._code_search_matrix()
        order, distances = _nearest_l2_arrays(
            decoded, query, len(self), norms=norms
        )
        hits: list[Match] = []
        for index, distance in zip(order, distances):
            payload = self.store._payloads[int(index)]
            if predicate is not None and not predicate(payload):
                continue
            if owned:
                payload = clone_payload(payload)
            hits.append(
                Match(
                    self.store._keys[int(index)],
                    float(distance),
                    payload,
                )
            )
            if len(hits) >= k:
                break
        return hits

    def _scan_candidates(self, where, span: int, limit: int | None = None):
        """Return ``(empty, candidates)`` for a filtered scan page.

        The estimate is an upper bound, so it can decide whether a filter is
        selective without materializing a candidate key set for broad shapes.
        A limited page walks keys directly when filling it takes fewer expected
        reads than the number of candidates in the set.
        """
        if span <= 0:
            return True, None
        estimate = self.store.payload_estimate_count(where)
        if estimate == 0:
            return True, None
        if estimate is not None and estimate * 4 < span:
            if limit is not None and estimate * estimate > limit * span:
                return False, None
            return False, self.store.payload_candidates(where)
        return False, None

    def scan_view(
        self,
        prefix: str | None = None,
        where=None,
        reverse: bool = False,
        include_vectors: bool = False,
    ) -> ScanView:
        """Capture an immutable view for consistent multi-page scans.

        The view copies keys and payloads at creation, so later writes do not
        change its pages. Use ``view.page(limit=..., after=...)`` to paginate.
        """
        self._check_open()
        if prefix is not None and not isinstance(prefix, str):
            raise ValueError("prefix must be a string or None")
        predicate = compile_where(where)
        ascending = self.store.ordered_keys()
        lo, hi = _key_range(ascending, prefix=prefix)
        candidate_keys = None
        from_candidates = False
        if predicate is not None:
            empty, candidate_keys = self._scan_candidates(where, hi - lo)
            if empty:
                return ScanView(
                    [], {}, {} if include_vectors else None, reverse=reverse
                )
        if candidate_keys is not None:
            key_list = sorted(candidate_keys)
            clo, chi = _key_range(key_list, prefix=prefix)
            indices = range(chi - 1, clo - 1, -1) if reverse else range(clo, chi)
            from_candidates = True
        else:
            key_list = ascending
            indices = range(hi - 1, lo - 1, -1) if reverse else range(lo, hi)
            from_candidates = False
        selected = []
        payloads = {}
        vectors = {} if include_vectors else None
        for index in indices:
            key = key_list[index]
            if from_candidates and key not in self.store:
                continue
            payload = self.store._payload_ref(key)
            if predicate is not None and not predicate(payload):
                continue
            selected.append(key)
            payloads[key] = clone_payload(payload)
            if vectors is not None:
                vectors[key] = np.asarray(
                    self.store.vector_for_key(key, copy=False), dtype=float
                ).copy()
        return ScanView(selected, payloads, vectors, reverse=reverse)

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
    ) -> ScanPage:
        """Return a key-ordered page, with an exclusive ``after`` cursor.

        ``start`` is inclusive and ``end`` is exclusive, independent of
        ``reverse``. ``after``/``before`` remain cursor bounds.
        """
        return self._scan_page(
            prefix=prefix,
            where=where,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
            owned=True,
        )

    def _scan_ref_page(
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
    ) -> ScanPage:
        """Internal read-only page; payloads are references, not copies.

        Callers must not mutate or expose returned payloads. Public ``scan()``
        still clones each payload at the boundary.
        """
        return self._scan_page(
            prefix=prefix,
            where=where,
            limit=limit,
            after=after,
            before=before,
            reverse=reverse,
            include_vectors=include_vectors,
            start=start,
            end=end,
            owned=False,
        )

    def _scan_page(
        self,
        *,
        prefix: str | None,
        where,
        limit: int,
        after: str | None,
        before: str | None,
        reverse: bool,
        include_vectors: bool,
        start: str | None,
        end: str | None,
        owned: bool,
    ) -> ScanPage:
        self._check_open()
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be a positive integer")
        for name, value in (
            ("prefix", prefix),
            ("after", after),
            ("before", before),
            ("start", start),
            ("end", end),
        ):
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{name} must be a string or None")
        predicate = compile_where(where)
        ascending = self.store.ordered_keys()
        lo, hi = _key_range(
            ascending,
            prefix=prefix,
            start=start,
            end=end,
            after=after,
            before=before,
            reverse=reverse,
        )
        candidate_keys = None
        from_candidates = False
        if predicate is not None:
            empty, candidate_keys = self._scan_candidates(
                where, hi - lo, limit=limit
            )
            if empty:
                return ScanPage(items=[], next_after=None, has_more=False)
        if candidate_keys is not None:
            key_list = sorted(candidate_keys)
            clo, chi = _key_range(
                key_list,
                prefix=prefix,
                start=start,
                end=end,
                after=after,
                before=before,
                reverse=reverse,
            )
            indices = range(chi - 1, clo - 1, -1) if reverse else range(clo, chi)
            from_candidates = True
        else:
            key_list = ascending
            indices = range(hi - 1, lo - 1, -1) if reverse else range(lo, hi)
            from_candidates = False
        items = []
        has_more = False
        for index in indices:
            key = key_list[index]
            if from_candidates and key not in self.store:
                continue
            payload = self.store._payload_ref(key)
            if predicate is not None and not predicate(payload):
                continue
            if len(items) >= limit:
                has_more = True
                break
            items.append(
                ScanItem(
                    key=key,
                    payload=clone_payload(payload) if owned else payload,
                    vector=(
                        self.store.vector_for_key(key)
                        if include_vectors
                        else None
                    ),
                )
            )
        return ScanPage(
            items=items,
            next_after=items[-1].key if has_more and items else None,
            has_more=has_more,
        )

    def flush(self):
        self._check_writable()
        return self.store.save()

    def compact(
        self,
        *,
        select_lane: bool = False,
        candidates_path=None,
        min_recall: float = 0.8,
    ) -> dict:
        """Flush the WAL into the snapshot and report the reclaimed bytes.

        With ``select_lane=True``, the first compact of a newly created
        compact collection consults the verified candidate ledger and either
        applies a compatible lane's compact codec settings or stays on the
        current default. One record under ``lane_selection`` explains the
        decision. Existing collections are never rewritten.
        """
        self._check_writable()
        lane_record = None
        if select_lane:
            lane_record = self._select_lane_for_compaction(
                candidates_path=candidates_path,
                min_recall=min_recall,
            )
        log_path = getattr(self.store, "log_path", None)
        wal_bytes = (
            log_path.stat().st_size
            if log_path is not None and log_path.exists()
            else 0
        )
        self.flush()
        result = {
            "path": str(self.path),
            "dim": self.dim,
            "count": len(self),
            "wal_bytes": wal_bytes,
            "snapshot_bytes": self.path.stat().st_size,
            "compacted": wal_bytes > 0,
        }
        if select_lane:
            result["lane_selection"] = copy.deepcopy(lane_record)
        return result

    def _lane_selection_record(
        self,
        *,
        applied: bool,
        selected_lane: str | None = None,
        default_lane: bool = True,
        reason: str,
        candidate_lane: str | None = None,
        candidate_spec_hash: str | None = None,
        corpus_profile: str | None = None,
        corpus_hash: str | None = None,
        evidence: str | None = None,
        min_recall: float,
        candidate_count: int = 0,
        source: str = "default",
    ) -> dict:
        return {
            "schema": "mycelium-lane-selection@1",
            "applied": bool(applied),
            "selected_lane": selected_lane,
            "default_lane": bool(default_lane),
            "reason": reason,
            "candidate_lane": candidate_lane,
            "candidate_spec_hash": candidate_spec_hash,
            "corpus_profile": corpus_profile,
            "corpus_hash": corpus_hash,
            "evidence": evidence,
            "dim": int(self.dim),
            "min_recall": float(min_recall),
            "candidate_count": int(candidate_count),
            "source": source,
        }

    def _select_lane_for_compaction(
        self,
        *,
        candidates_path=None,
        min_recall: float = 0.8,
    ) -> dict:
        from .lane_select import compact_codec_for_lane, recommend_verified_lane
        from .store.lane_spec import LaneSpec

        if (
            isinstance(min_recall, bool)
            or not isinstance(min_recall, (int, float))
            or not math.isfinite(float(min_recall))
            or not 0.0 <= float(min_recall) <= 1.0
        ):
            raise ValueError(
                "min_recall must be a finite number between 0 and 1"
            )
        min_recall = float(min_recall)
        if not self.store.compact:
            return self._lane_selection_record(
                applied=False,
                reason="compact_disabled",
                min_recall=min_recall,
            )
        existing = getattr(self.store, "lane_selection", None)
        codes = getattr(self.store, "_codes", None) or []
        created_new = bool(getattr(self, "_created_new_collection", False))
        snapshot_count = getattr(self.store, "snapshot_count", None)
        # ``mycelium init`` writes an empty snapshot before any vectors exist.
        # Its first compact is still a new collection: no records, codes, or
        # fitted codec exist to preserve. Any snapshot with records stays
        # immutable under this opt-in path.
        empty_initial_snapshot = (
            self.path.exists()
            and snapshot_count == 0
            and existing is None
        )
        eligible_first_compact = (
            (created_new and not self.path.exists() or empty_initial_snapshot)
            and getattr(self.store, "_codec", None) is None
            and not any(code is not None for code in codes)
        )
        if not eligible_first_compact:
            if isinstance(existing, dict):
                record = copy.deepcopy(existing)
                record["applied"] = False
                record["reason"] = "existing_collection_unchanged"
                record["default_lane"] = bool(
                    record.get("default_lane", record.get("selected_lane") is None)
                )
                record["dim"] = int(self.dim)
                record["min_recall"] = min_recall
                return record
            return self._lane_selection_record(
                applied=False,
                default_lane=True,
                reason="existing_collection_unchanged",
                min_recall=min_recall,
            )
        recommendation = recommend_verified_lane(
            self.dim,
            candidates_path=candidates_path,
            min_recall=min_recall,
            require_real=True,
            compact_compatible=True,
        )
        if not recommendation.get("found"):
            best = recommend_verified_lane(
                self.dim,
                candidates_path=candidates_path,
                min_recall=min_recall,
                require_real=True,
            )
            if best.get("found"):
                record = self._lane_selection_record(
                    applied=False,
                    default_lane=True,
                    reason="candidate_unsupported",
                    candidate_lane=best.get("selected_lane"),
                    candidate_spec_hash=best.get("spec_hash"),
                    corpus_profile=best.get("corpus_profile"),
                    corpus_hash=best.get("corpus_hash"),
                    evidence=best.get("evidence"),
                    min_recall=min_recall,
                    candidate_count=int(best.get("candidate_count") or 0),
                    source="default",
                )
            else:
                record = self._lane_selection_record(
                    applied=False,
                    default_lane=True,
                    reason="no_verified_candidate",
                    min_recall=min_recall,
                    candidate_count=0,
                    source="default",
                )
            self.store.lane_selection = record
            return record
        spec = LaneSpec.from_dict(recommendation["spec"])
        settings = compact_codec_for_lane(spec)
        if settings is None:
            raise ValueError("recommended lane is not compact-compatible")
        self.store.apply_compact_lane(settings)
        record = self._lane_selection_record(
            applied=True,
            selected_lane=spec.lane_id(),
            default_lane=False,
            reason="verified_candidate_selected",
            candidate_lane=spec.lane_id(),
            candidate_spec_hash=spec.spec_hash(),
            corpus_profile=recommendation.get("corpus_profile"),
            corpus_hash=recommendation.get("corpus_hash"),
            evidence=recommendation.get("evidence"),
            min_recall=min_recall,
            candidate_count=int(recommendation.get("candidate_count") or 0),
            source="verified-candidate-ledger",
        )
        self.store.lane_selection = record
        return record

    def refit(self, vectors=None) -> dict:
        """Refit the lane, re-encode every code, and save atomically."""
        self._check_writable()
        result = self.store.refit(vectors)
        self.dim = self.store.dim
        return result

    def export_portable(
        self,
        output,
        *,
        checksum: bool = True,
        fsync: bool = True,
        release_lane: bool = False,
        created: str | None = None,
        sort_keys: bool = False,
        timestamps: bool = True,
        format: str = "mycs3",
    ):
        self._check_open()
        if self.readonly:
            if self._pending_wal():
                raise RuntimeError(
                    "read-only handle has unflushed WAL records; "
                    "open the database writable to export"
                )
        else:
            self.flush()
        return export_store(
            self.store,
            output,
            checksum=checksum,
            fsync=fsync,
            release_lane=release_lane,
            created=created,
            sort_keys=sort_keys,
            timestamps=timestamps,
            format=format,
        )

    def branch_store(self, root=None):
        from .branches import BranchStore

        return BranchStore.for_db(self, root)

    def branch(self, name: str, message: str | None = None, root=None, parent=None):
        """Create an immutable named branch from the current flushed snapshot."""
        return self.branch_store(root).create(name, message, parent=parent)

    def branches(self, root=None):
        return self.branch_store(root).list()

    def backup(self, destination) -> dict:
        """Write a consistent snapshot copy of the database to ``destination``.

        A writable handle flushes first, so the copy includes every
        acknowledged write. A read-only handle is copied only when its WAL is
        empty; otherwise the on-disk snapshot is stale and the call fails
        closed. The destination is replaced atomically.
        """
        self._check_open()
        if getattr(self, "portable", False):
            raise RuntimeError(
                "cannot back up a portable read-only handle; import_portable first"
            )
        if self.readonly:
            if self._pending_wal():
                raise RuntimeError(
                    "read-only handle has unflushed WAL records; "
                    "open the database writable to back it up"
                )
        else:
            self.flush()
        source = self.path
        if not source.is_file():
            raise RuntimeError("database has no snapshot to back up")
        data = source.read_bytes()
        target = Path(destination)
        _atomic_write_bytes(target, data)
        return {
            "path": str(target),
            "bytes": len(data),
            "count": len(self),
            "dim": self.dim,
            "sha256": _sha256_bytes(data),
        }

    def _verify_backing_snapshot(self) -> dict | None:
        if getattr(self, "portable", False):
            try:
                manifest, _, magic = read_snapshot(self.path)
                snapshot = load_portable(self.path)
            except ValueError:
                raise
            except Exception as error:
                raise ValueError(f"portable snapshot is corrupt: {error}") from error
            if int(manifest.get("dim", -1)) != self.dim:
                raise ValueError(
                    "portable snapshot dimension does not match the open handle"
                )
            if snapshot.count != len(self):
                raise ValueError(
                    "portable snapshot count does not match the open handle"
                )
            data = self.path.read_bytes()
            return {
                "path": str(self.path),
                "format": magic.strip().decode("ascii"),
                "bytes": len(data),
                "sha256": _sha256_bytes(data),
                "count": snapshot.count,
                "dim": snapshot.dim,
                "delta_records": snapshot.delta_records,
                "delta_deletes": snapshot.delta_deletes,
                "delta_bytes": snapshot.delta_bytes,
                "delta_duplicates": snapshot.delta_duplicates,
                "delta_duplicate_records": snapshot.delta_duplicate_records,
            }
        if not self.path.is_file():
            return None
        try:
            loaded = MyceliumKV.load(
                self.path, repair_wal=False, log=False, auto_flush=False
            )
        except Exception as error:
            raise ValueError(f"snapshot is corrupt or unreadable: {error}") from error
        if loaded.dim != self.dim:
            raise ValueError(f"snapshot dimension is {loaded.dim}, not {self.dim}")
        pending = self._pending_wal()
        if not pending and loaded.keys() != self.store.keys():
            raise ValueError("snapshot keys do not match the open database")
        if not pending and len(loaded) != len(self.store):
            raise ValueError("snapshot count does not match the open database")
        data = self.path.read_bytes()
        return {
            "path": str(self.path),
            "bytes": len(data),
            "sha256": _sha256_bytes(data),
            "count": len(loaded),
            "dim": loaded.dim,
        }

    def verify(self) -> dict:
        """Check the in-memory store and its backing snapshot.

        Raises ``ValueError`` for corrupt, truncated, or wrong-dimension
        backing data and ``RuntimeError`` for a closed handle. Read-only
        handles are verified without mutation.
        """
        self._check_open()
        self.store._compact_deleted()
        keys = self.store.keys()
        if len(keys) != len(set(keys)):
            raise ValueError("database has duplicate keys")
        vectors_loaded = bool(getattr(self.store, "vectors_loaded", True))
        vectors = self.store._vectors
        payloads = self.store._payloads
        if vectors_loaded:
            if not (len(keys) == len(vectors) == len(payloads)):
                raise ValueError("database keys, vectors, and payloads disagree")
        elif len(keys) != len(payloads):
            raise ValueError("database keys and payloads disagree")
        if len(self.store._key_to_id) != len(keys):
            raise ValueError("database key index is inconsistent")
        for index, key in enumerate(keys):
            if self.store._key_to_id.get(key) != index:
                raise ValueError("database key index is inconsistent")
            payload = payloads[index]
            try:
                validate_payload(payload, f"payload for {key!r}")
            except ValueError as error:
                raise ValueError(
                    f"payload for {key!r} is not JSON-serializable"
                ) from error
            if vectors_loaded:
                array = np.asarray(vectors[index], dtype=float)
                if array.shape != (self.dim,):
                    raise ValueError(
                        f"vector for {key!r} has dimension {array.size}, "
                        f"expected {self.dim}"
                    )
                if not np.all(np.isfinite(array)):
                    raise ValueError(
                        f"vector for {key!r} contains non-finite values"
                    )

        issues: list[str] = []
        payload_index_ok = None
        if self.store._payload_index is not None:
            try:
                fresh = PayloadIndex(self.store._keys, self.store._payloads)
                live = self.store._payload_index
                payload_index_ok = (
                    live._keys == fresh._keys
                    and live._values == fresh._values
                    and live._exists == fresh._exists
                    and live._ordered == fresh._ordered
                )
            except Exception:
                payload_index_ok = False
            if not payload_index_ok:
                issues.append("payload index is stale or inconsistent")

        codes_ok = None
        if self.store.compact:
            codes = self.store._codes
            if codes is None or len(codes) != len(keys):
                raise ValueError("compact database code count does not match its keys")
            codec = self.store._codec
            if codec is not None:
                width = getattr(codec, "nbytes", None)
                for key, code in zip(keys, codes):
                    if code is None:
                        raise ValueError(f"missing compact code for {key!r}")
                    if width is not None and len(bytes(code)) != width:
                        raise ValueError(f"compact code for {key!r} has the wrong width")
                _verify_compact_codes(codec, keys, codes)
                codes_ok = True
            elif any(code is not None for code in codes):
                # Codes are only produced once a codec is fitted at flush time.
                raise ValueError("compact database has codes but no fitted codec")

        fit = self.store.fit_report() if self.store.compact else None
        snapshot = self._verify_backing_snapshot()
        portable = bool(getattr(self, "portable", False))
        wal = self._wal_state()
        degraded = bool(wal["repaired"] and not wal["acknowledged"])
        return {
            "ok": not degraded and not issues,
            "degraded": degraded,
            "issues": issues,
            "payload_index_ok": payload_index_ok,
            "path": str(self.path),
            "dim": self.dim,
            "count": len(keys),
            "index": self.store.index_name,
            "compact": bool(self.store.compact),
            "codec": self.store.compact_codec if self.store.compact else None,
            "lane": self.lane,
            "space": self.space,
            "scanned": self.scanned,
            "saturation": fit["saturation"] if fit else None,
            "reconstruction": fit["reconstruction"] if fit else None,
            "fit_generation": fit["generation"] if fit else 0,
            "fit_sha256": fit["sha256"] if fit else None,
            "fit_basis": fit["basis"] if fit else None,
            "portable": portable,
            "keys_ok": True,
            "vectors_ok": True if vectors_loaded else None,
            "payloads_ok": True,
            "codes_ok": codes_ok,
            "wal_pending": False if portable else self._pending_wal(),
            "wal": wal,
            "snapshot": snapshot,
        }

    def stats(self) -> dict:
        self._check_open()
        stats = {
            "path": str(self.path),
            "dim": self.dim,
            "count": len(self),
            "index": self.store.index_name,
            "index_ready": self.store._index is not None and not self.store._dirty,
            "compact": self.store.compact,
            "codec": self.store.compact_codec if self.store.compact else None,
            "lane": self.lane,
            "space": self.space,
            "scanned": self.scanned,
            "lane_visibility": self.store.lane_visibility,
            "fit_generation": (
                self.store.fit_generation if self.store.compact else 0
            ),
            "fit_sha256": self.store.fit_sha256 if self.store.compact else None,
            "fit_basis": self.store.fit_basis if self.store.compact else None,
            "saturation": self.store.fit_saturation if self.store.compact else None,
            "reconstruction": (
                self.store.fit_reconstruction if self.store.compact else None
            ),
            "lane_selection": self.lane_selection,
            "wal": self._wal_state(),
            "payload_index": self.store.payload_index_stats(),
        }
        if getattr(self, "portable", False):
            stats["delta"] = {
                "records": self.store.delta_records,
                "deletes": self.store.delta_deletes,
                "bytes": self.store.delta_bytes,
                "duplicates": self.store.delta_duplicates,
                "duplicate_records": self.store.delta_duplicate_records,
            }
        return stats

    @property
    def lane_selection(self) -> dict | None:
        """The persisted first-compact lane selection record, when present."""
        if not self.store.compact:
            return None
        record = getattr(self.store, "lane_selection", None)
        return copy.deepcopy(record) if isinstance(record, dict) else None

    @property
    def lane(self) -> dict | None:
        """The declared lane, or ``None`` for an uncompressed database."""
        if not self.store.compact:
            return None
        name = self.store.compact_codec
        residual = (
            int(self.store.residual_bits) if name in RESIDUAL_CODECS else 0
        )
        try:
            return lane_block(name, self.dim, self.store.compact_bits, residual)
        except ValueError:
            return None

    @property
    def scanned(self) -> str:
        """What a plain ``search`` scores against: the vectors or the codes."""
        if getattr(self, "portable", False):
            return "codes"
        if self.store.compact and (not self.store._vectors or not len(self.store)):
            return "codes"
        return "vectors"

    def close(self):
        if self._closed:
            return
        try:
            if not self.readonly:
                self.flush()
        finally:
            self._closed = True
            if self._lock is not None:
                self._lock.release()
