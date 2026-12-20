"""Shared-reader / exclusive-writer lock for a local database path."""

from __future__ import annotations

import errno
import os
from pathlib import Path

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _LOCKFILE_FAIL_IMMEDIATELY = 0x1
    _LOCKFILE_EXCLUSIVE_LOCK = 0x2

    class _OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _lock_file_ex = _kernel32.LockFileEx
    _lock_file_ex.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_OVERLAPPED),
    ]
    _lock_file_ex.restype = wintypes.BOOL
    _unlock_file_ex = _kernel32.UnlockFileEx
    _unlock_file_ex.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_OVERLAPPED),
    ]
    _unlock_file_ex.restype = wintypes.BOOL

    def _windows_lock(handle, *, shared: bool):
        overlapped = _OVERLAPPED()
        flags = _LOCKFILE_FAIL_IMMEDIATELY
        if not shared:
            flags |= _LOCKFILE_EXCLUSIVE_LOCK
        if not _lock_file_ex(
            msvcrt.get_osfhandle(handle.fileno()),
            flags,
            0,
            1,
            0,
            ctypes.byref(overlapped),
        ):
            raise OSError(ctypes.get_last_error(), "LockFileEx failed")
        return overlapped

    def _windows_unlock(handle, overlapped) -> None:
        if not _unlock_file_ex(
            msvcrt.get_osfhandle(handle.fileno()),
            0,
            1,
            0,
            ctypes.byref(overlapped),
        ):
            raise OSError(ctypes.get_last_error(), "UnlockFileEx failed")


class DatabaseLockedError(RuntimeError):
    """Another process already owns the database writer lock."""


class FileLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None
        self._overlapped = None
        self.shared = False
        self.lockless = False

    @property
    def held(self) -> bool:
        return self._handle is not None

    def _open_handle(self, shared: bool):
        # Shared readers only need to read the sidecar to take an flock. Opening
        # it "a+" requires write access, so a read-only database or read-only
        # media would fail to open for reading. Writers still open it "a+".
        if shared:
            try:
                return open(self.path, "rb")
            except FileNotFoundError:
                try:
                    return open(self.path, "a+b")
                except OSError as exc:
                    # A read-only medium may have no lock sidecar. Shared
                    # readers can still read it safely; writers could not have
                    # created a sidecar there either.
                    if exc.errno in (errno.EACCES, errno.EROFS, errno.EPERM):
                        return None
                    raise
        return open(self.path, "a+")

    def acquire(self, shared: bool = False) -> "FileLock":
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            if not shared or not self.path.parent.is_dir():
                raise
        handle = self._open_handle(shared)
        if handle is None:
            self.shared = True
            self.lockless = True
            self._handle = None
            return self
        try:
            if fcntl is not None:
                mode = fcntl.LOCK_SH if shared else fcntl.LOCK_EX
                fcntl.flock(handle.fileno(), mode | fcntl.LOCK_NB)
            else:  # pragma: no cover - Windows
                self._overlapped = _windows_lock(handle, shared=shared)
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
                if self._overlapped is not None:
                    _windows_unlock(handle, self._overlapped)
                    self._overlapped = None
        finally:
            handle.close()
