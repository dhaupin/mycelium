"""Small durable database facade over the KV, WAL, and snapshot layers.

The facade keeps the public surface narrow: open, put, get, delete, search,
flush, and export. Index/codec choices still pass through to ``MyceliumKV``, so
D4/E8/IVF lanes can be selected per database.
"""

from __future__ import annotations

from pathlib import Path

from .portable import export_snapshot
from .store import Match, MyceliumKV


class MyceliumDB:
    """Open or create a persistent Mycelium database."""

    def __init__(self, path, dim: int | None = None, **options):
        self.path = Path(path)
        if self.path.exists():
            loaded = MyceliumKV.load(self.path, **options)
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
        self.dim = self.store.dim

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
        database.portable = True
        return database

    def __len__(self) -> int:
        return len(self.store)

    def __contains__(self, key: str) -> bool:
        return key in self.store

    def keys(self) -> list[str]:
        return self.store.keys()

    def put(self, key: str, vector, payload=None) -> "MyceliumDB":
        self.store.put(key, vector, payload)
        return self

    def put_many(self, keys, vectors, payloads=None) -> "MyceliumDB":
        self.store.put_many(keys, vectors, payloads)
        return self

    def get(self, key: str):
        return self.store.get(key)

    def delete(self, key: str) -> "MyceliumDB":
        self.store.delete(key)
        return self

    def search(self, vector, k: int = 10, **kwargs) -> list[Match]:
        return self.store.nearest(vector, k=k, **kwargs)

    def flush(self):
        return self.store.save()

    def export_portable(self, output, *, checksum: bool = True, fsync: bool = True):
        self.flush()
        return export_snapshot(self.path, output, checksum=checksum, fsync=fsync)

    def stats(self) -> dict:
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
        return self.flush()
