"""Small filesystem helpers shared by storage modules."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


def fsync_directory(directory: Path) -> None:
    """Flush a directory entry update, ignoring platforms without directory fsync."""
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def sha256_file(path: Path) -> str:
    """Return the SHA-256 hex digest of a file without loading it into memory."""
    with path.open("rb") as handle:
        if hasattr(hashlib, "file_digest"):
            return hashlib.file_digest(handle, "sha256").hexdigest()
        digest = hashlib.sha256()
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
        return digest.hexdigest()
