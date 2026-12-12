"""Named, immutable branches over local Mycelium snapshots.

A branch is a copy of one flushed database snapshot plus a small manifest with
its parent, creation time, hash, count, dimension, and lane. Branching never
changes the source database. Checking out restores the branch snapshot into a
new writable database and moves ``HEAD`` to that branch.

This is local time travel, not a distributed version control system. There is
no merge, remote, or concurrent branch writer.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

FORMAT = "mycelium-branch@1"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class BranchStore:
    def __init__(self, root, db=None):
        self.root = Path(root)
        self.db = db

    @classmethod
    def for_db(cls, db, root=None) -> "BranchStore":
        return cls(root or Path(f"{db.path}.branches"), db)

    def create(self, name: str, message: str | None = None, parent: str | None = None):
        if self.db is None:
            raise RuntimeError("create needs a database handle")
        if getattr(self.db, "portable", False):
            raise RuntimeError("cannot branch a portable read-only handle")
        if self.db.readonly:
            if self.db._pending_wal():
                raise RuntimeError(
                    "read-only handle has unflushed WAL records; open it writable "
                    "to branch"
                )
        else:
            self.db.flush()
        self._check_name(name)
        directory = self.root / "branches" / name
        if directory.exists():
            raise FileExistsError(f"branch already exists: {name}")
        parent_name = parent if parent is not None else self.head()
        if parent_name is not None and not (self.root / "branches" / parent_name).is_dir():
            raise KeyError(f"parent branch does not exist: {parent_name}")
        data = Path(self.db.path).read_bytes()
        manifest = {
            "format": FORMAT,
            "name": name,
            "parent": parent_name,
            "created": datetime.now(timezone.utc).isoformat(),
            "snapshot": "snapshot.myc",
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
            "count": len(self.db),
            "dim": self.db.dim,
            "lane": self.db.lane,
            "message": message,
        }
        temporary = self.root / "branches" / f".{name}.tmp-{os.getpid()}"
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        try:
            _write_bytes(temporary / "snapshot.myc", data)
            _write_json(temporary / "branch.json", manifest)
            os.replace(temporary, directory)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        if self.head() is None:
            self.set_head(name)
        return manifest

    def list(self):
        root = self.root / "branches"
        if not root.is_dir():
            return []
        branches = []
        for directory in sorted(root.iterdir(), key=lambda item: item.name):
            if directory.is_dir() and not directory.name.startswith("."):
                branches.append(self._read(directory))
        return branches

    def get(self, name: str):
        self._check_name(name)
        directory = self.root / "branches" / name
        if not directory.is_dir():
            raise KeyError(f"branch does not exist: {name}")
        return self._read(directory)

    def head(self):
        path = self.root / "HEAD"
        try:
            name = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        return name or None

    def set_head(self, name: str):
        self.get(name)
        _write_text(self.root / "HEAD", name + "\n")

    def log(self, name: str | None = None):
        current = name if name is not None else self.head()
        if current is None:
            return []
        entries = []
        seen = set()
        while current is not None:
            if current in seen:
                raise ValueError(f"branch parent cycle at {current}")
            seen.add(current)
            entry = self.get(current)
            entries.append(entry)
            current = entry.get("parent")
        return entries

    def checkout(self, name: str, target, overwrite: bool = False):
        from .db import MyceliumDB

        entry = self.get(name)
        snapshot = self.root / "branches" / name / entry["snapshot"]
        database = MyceliumDB.restore(
            snapshot, target, overwrite=overwrite, dim=entry.get("dim")
        )
        self.set_head(name)
        return database

    def delete(self, name: str, *, force: bool = False):
        entry = self.get(name)
        if not force and self.head() == name:
            raise ValueError(f"cannot delete HEAD branch without force: {name}")
        shutil.rmtree(self.root / "branches" / name)
        if self.head() == name:
            (self.root / "HEAD").unlink(missing_ok=True)
        return entry

    def gc(self, keep: int = 10):
        if keep < 0:
            raise ValueError("keep must not be negative")
        branches = self.list()
        branches.sort(key=lambda entry: entry.get("created") or "", reverse=True)
        keep_names = {entry["name"] for entry in branches[:keep]}
        head = self.head()
        removed = []
        for entry in branches[keep:]:
            if entry["name"] == head:
                keep_names.add(entry["name"])
                continue
            self.delete(entry["name"], force=True)
            removed.append(entry["name"])
        return {"kept": sorted(keep_names), "removed": sorted(removed)}

    def _read(self, directory: Path):
        try:
            manifest = json.loads((directory / "branch.json").read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"cannot read branch {directory.name}: {error}") from error
        if manifest.get("format") != FORMAT:
            raise ValueError(f"branch {directory.name} has an unknown format")
        if manifest.get("name") != directory.name:
            raise ValueError(f"branch {directory.name} has a mismatched name")
        snapshot = directory / manifest.get("snapshot", "")
        if not snapshot.is_file():
            raise ValueError(f"branch {directory.name} is missing its snapshot")
        actual = hashlib.sha256(snapshot.read_bytes()).hexdigest()
        if actual != manifest.get("sha256"):
            raise ValueError(f"branch {directory.name} snapshot checksum mismatch")
        return manifest

    @staticmethod
    def _check_name(name: str):
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"invalid branch name: {name!r}")


def _write_bytes(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


def _write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _write_json(path: Path, data: dict):
    _write_text(
        path,
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False),
    )
