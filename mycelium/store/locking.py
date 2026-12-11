"""Shared-reader / exclusive-writer lock for a local database path."""

from __future__ import annotations

import os
from pathlib import Path

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
    import msvcrt


class DatabaseLockedError(RuntimeError):
    """Another process already owns the database writer lock."""


class FileLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None
        self.shared = False

    @property
    def held(self) -> bool:
        return self._handle is not None

    def _open_handle(self, shared: bool):
        # Shared readers only need to read the sidecar to take an flock. Opening
        # it "a+" requires write access, so a read-only database or read-only
        # media would fail to open for reading. Writers still open it "a+".
        if shared and fcntl is not None:
            try:
                return open(self.path, "rb")
            except FileNotFoundError:
                return open(self.path, "a+b")
        return open(self.path, "a+")

    def acquire(self, shared: bool = False) -> "FileLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = self._open_handle(shared)
        try:
            if fcntl is not None:
                mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                fcntl.flock(handle.fileno(), mode | fcntl.LOCK_NB)
            else:  # pragma: no cover - Windows
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except (BlockingIOError, OSError) as exc:
            handle.close()
            raise DatabaseLockedError(
                f"database is locked by another process: {self.path}"
            ) from exc
        if not shared:
            handle.seek(0)
            handle.truncate()
            handle.write(f"{os.getpid()}\n")
            handle.flush()
        self.shared = shared
        self._handle = handle
        return self

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            else:  # pragma: no cover - Windows
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        finally:
            handle.close()
