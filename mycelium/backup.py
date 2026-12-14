"""Checksummed local backups of a flushed Mycelium database.

A backup is a directory with a snapshot copy and a small manifest. It is not a
branch: it has no parent, HEAD, checkout, or merge semantics. Creating one
flushes the database first, then copies the snapshot atomically. Restoring
validates the checksum before touching the target.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "mycelium-backup@1"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _reject_constant(value: str):
    raise ValueError(f"backup manifest has a non-finite number: {value}")


class BackupStore:
    def __init__(self, root, db=None):
        self.root = Path(root)
        self.db = db

    @classmethod
    def for_db(cls, db, root=None) -> "BackupStore":
        return cls(root or Path(f"{db.path}.backups"), db)

    def create(self, name: str | None = None, message: str | None = None):
        if self.db is None:
            raise RuntimeError("create needs a database handle")
        if getattr(self.db, "portable", False):
            raise RuntimeError("cannot back up a portable read-only handle")
        if self.db.readonly:
            if self.db._pending_wal():
                raise RuntimeError(
                    "read-only handle has unflushed WAL records; open it writable "
                    "to back up"
                )
        else:
            self.db.flush()
        name = name or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        self._check_name(name)
        directory = self.root / "backups" / name
        if directory.exists():
            raise FileExistsError(f"backup already exists: {name}")
        data = Path(self.db.path).read_bytes()
        manifest = {
            "format": FORMAT,
            "name": name,
            "created": datetime.now(timezone.utc).isoformat(),
            "source": str(self.db.path),
            "snapshot": "snapshot.myc",
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "count": len(self.db),
            "dim": self.db.dim,
            "lane": self.db.lane,
            "message": message,
        }
        self._publish(name, data, manifest)
        return manifest

    def list(self):
        root = self.root / "backups"
        if not root.is_dir():
            return []
        return [
            self._read(directory)
            for directory in sorted(root.iterdir(), key=lambda item: item.name)
            if (
                directory.is_dir()
                and not directory.is_symlink()
                and not directory.name.startswith(".")
            )
        ]

    def get(self, name: str):
        self._check_name(name)
        directory = self.root / "backups" / name
        if directory.is_symlink():
            raise ValueError(f"backup directory is a symlink: {name}")
        if not directory.is_dir():
            raise KeyError(f"backup does not exist: {name}")
        return self._read(directory)

    def verify(self, name: str):
        entry = self.get(name)
        snapshot = self.root / "backups" / name / entry["snapshot"]
        actual = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        return {
            "name": name,
            "ok": actual == entry["sha256"],
            "sha256": actual,
            "bytes": snapshot.stat().st_size,
            "count": entry.get("count"),
            "dim": entry.get("dim"),
        }

    def restore(self, name: str, target, overwrite: bool = False):
        from .db import MyceliumDB

        entry = self.get(name)
        snapshot = self.root / "backups" / name / entry["snapshot"]
        actual = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        if actual != entry.get("sha256"):
            raise ValueError(f"backup {name} snapshot checksum mismatch")
        return MyceliumDB.restore(
            snapshot, target, overwrite=overwrite, dim=entry.get("dim")
        )

    def delete(self, name: str):
        entry = self.get(name)
        shutil.rmtree(self.root / "backups" / name)
        return entry

    def prune(self, keep: int = 10):
        if isinstance(keep, bool) or not isinstance(keep, int) or keep < 0:
            raise ValueError("keep must be a non-negative integer")
        backups = self.list()
        backups.sort(key=lambda entry: entry.get("created") or "", reverse=True)
        removed = []
        for entry in backups[keep:]:
            self.delete(entry["name"])
            removed.append(entry["name"])
        return {
            "kept": sorted(entry["name"] for entry in backups[:keep]),
            "removed": sorted(removed),
        }

    def _publish(self, name: str, data: bytes, manifest: dict):
        directory = self.root / "backups" / name
        temporary = self.root / "backups" / f".{name}.tmp-{os.getpid()}"
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        try:
            _write_bytes(temporary / "snapshot.myc", data)
            _write_json(temporary / "backup.json", manifest)
            os.replace(temporary, directory)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        return manifest

    def _read(self, directory: Path):
        manifest_path = directory / "backup.json"
        if manifest_path.is_symlink():
            raise ValueError(f"backup {directory.name} has a symlinked manifest")
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"cannot read backup {directory.name}: {error}") from error
        if not isinstance(manifest, dict):
            raise ValueError(f"backup {directory.name} manifest is not an object")
        if manifest.get("format") != FORMAT:
            raise ValueError(f"backup {directory.name} has an unknown format")
        if manifest.get("name") != directory.name:
            raise ValueError(f"backup {directory.name} has a mismatched name")
        snapshot_name = manifest.get("snapshot", "")
        if not isinstance(snapshot_name, str) or not NAME_PATTERN.fullmatch(snapshot_name):
            raise ValueError(f"backup {directory.name} has an unsafe snapshot path")
        snapshot = directory / snapshot_name
        if snapshot.is_symlink():
            raise ValueError(f"backup {directory.name} has a symlinked snapshot")
        if not snapshot.is_file():
            raise ValueError(f"backup {directory.name} is missing its snapshot")
        actual = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        if actual != manifest.get("sha256"):
            raise ValueError(f"backup {directory.name} snapshot checksum mismatch")
        return manifest

    @staticmethod
    def _check_name(name: str):
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"invalid backup name: {name!r}")


def _write_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    os.replace(temporary, path)
