"""Small durable database facade over the KV, WAL, and snapshot layers.

The facade keeps the public surface narrow: open, put, get, delete, search,
flush, and export. ``readonly=True`` takes a shared lock and rejects mutation.
Index/codec choices still pass through to ``MyceliumKV``, so D4/E8/IVF lanes
can be selected per database.
"""

from __future__ import annotations

from pathlib import Path

from .portable import export_snapshot
from .store import Match, MyceliumKV
from .store.locking import FileLock


class MyceliumDB:
    """Open or create a persistent Mycelium database."""

    def __init__(self, path, dim: int | None = None, readonly: bool = False, **options):
        self.path = Path(path)
        self.readonly = readonly
        self._closed = False
        if readonly and not self.path.exists():
            raise FileNotFoundError(f"database does not exist: {self.path}")
        self._lock = FileLock(Path(f"{self.path}.lock")).acquire(shared=readonly)
        try:
            if self.path.exists():
                loaded = MyceliumKV.load(
                    self.path, repair_wal=not readonly, **options
                )
                if dim is not None and dim != loaded.dim:
                    raise ValueError(f"database dimension is {loaded.dim}, not {dim}")
                self.store = loaded
            else:
                if dim is None:
                    raise ValueError("dim is required when creating a database")
                defaults = {
                    "compact": dim % 8 == 0,
                    "auto_flush": False,
                    "fsync": True,
                }
                defaults.update(options)
                self.store = MyceliumKV(dim, path=self.path, **defaults)
                # A crash before the first snapshot leaves only the WAL; replay
                # it so fsync-acknowledged writes survive the reopen.
                self.store._replay_log()
            self.dim = self.store.dim
        except Exception:
            self._lock.release()
            raise

    @classmethod
    def open(cls, path, dim: int | None = None, **options) -> "MyceliumDB":
        return cls(path, dim=dim, **options)

    @classmethod
    def open_portable(cls, path, **options) -> "MyceliumDB":
        """Open a Node ``MYCS3`` plus delta read-only; use ``store.save`` to write."""
        store = MyceliumKV.from_portable(path, **options)
        database = cls.__new__(cls)
        database.path = Path(path)
        database.store = store
        database.dim = store.dim
        database.readonly = True
        database.portable = True
        database._closed = False
        database._lock = None
        return database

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

    def put(self, key: str, vector, payload=None) -> "MyceliumDB":
        self._check_writable()
        self.store.put(key, vector, payload)
        return self

    def put_many(self, keys, vectors, payloads=None) -> "MyceliumDB":
        self._check_writable()
        self.store.put_many(keys, vectors, payloads)
        return self

    def get(self, key: str):
        self._check_open()
        return self.store.get(key)

    def delete(self, key: str) -> "MyceliumDB":
        self._check_writable()
        self.store.delete(key)
        return self

    def search(self, vector, k: int = 10, **kwargs) -> list[Match]:
        self._check_open()
        return self.store.nearest(vector, k=k, **kwargs)

    def flush(self):
        self._check_writable()
        return self.store.save()

    def export_portable(self, output, *, checksum: bool = True, fsync: bool = True):
        self._check_open()
        if not self.readonly:
            self.flush()
        return export_snapshot(self.path, output, checksum=checksum, fsync=fsync)

    def stats(self) -> dict:
        self._check_open()
        return {
            "path": str(self.path),
            "dim": self.dim,
            "count": len(self),
            "index": self.store.index_name,
            "compact": self.store.compact,
            "codec": self.store.compact_codec if self.store.compact else None,
            "wal": str(self.store.log_path) if self.store.log_path else None,
        }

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
