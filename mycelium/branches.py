"""Named, immutable branches over local Mycelium snapshots.

A branch is a copy of one flushed database snapshot plus a small manifest with
its parent, creation time, hash, count, dimension, and lane. Branching never
changes the source database. Checking out restores the branch snapshot into a
new writable database and moves ``HEAD`` to that branch.

This is local time travel, not a distributed version control system. Merge is a
three-way operation over immutable branch snapshots; there is no remote or
concurrent branch writer.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .fsutil import fsync_directory, sha256_file as _sha256_file
from .jsonutil import clone_payload, json_equal

FORMAT = "mycelium-branch@1"
NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _reject_constant(value: str):
    raise ValueError(f"branch manifest has a non-finite number: {value}")


class MergeConflict(ValueError):
    def __init__(self, conflicts):
        super().__init__(f"merge has {len(conflicts)} conflict(s)")
        self.conflicts = conflicts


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
        if parent_name is not None:
            self._check_name(parent_name)
        if parent_name is not None and not (self.root / "branches" / parent_name).is_dir():
            raise KeyError(f"parent branch does not exist: {parent_name}")
        source = Path(self.db.path)
        count = len(self.db)
        dim = self.db.dim
        space = getattr(self.db, "space", None)
        lane = self.db.lane
        temporary = self.root / "branches" / f".{name}.tmp-{os.getpid()}"
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        try:
            sha256, size = _copy_with_sha256(source, temporary / "snapshot.myc")
            manifest = {
                "format": FORMAT,
                "name": name,
                "parent": parent_name,
                "created": datetime.now(timezone.utc).isoformat(),
                "snapshot": "snapshot.myc",
                "sha256": sha256,
                "bytes": size,
                "count": count,
                "dim": dim,
                "space": space,
                "lane": lane,
                "message": message,
            }
            _write_json(temporary / "branch.json", manifest)
            fsync_directory(temporary)
            os.replace(temporary, directory)
            fsync_directory(directory.parent)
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
            if (
                directory.is_dir()
                and not directory.is_symlink()
                and not directory.name.startswith(".")
            ):
                branches.append(self._read(directory))
        return branches

    def get(self, name: str):
        self._check_name(name)
        directory = self.root / "branches" / name
        if directory.is_symlink():
            raise ValueError(f"branch directory is a symlink: {name}")
        if not directory.is_dir():
            raise KeyError(f"branch does not exist: {name}")
        return self._read(directory)

    def head(self):
        path = self.root / "HEAD"
        if path.is_symlink():
            raise ValueError("branch HEAD is a symlink")
        try:
            name = path.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return None
        except UnicodeDecodeError as error:
            raise ValueError(f"branch HEAD is not valid UTF-8: {error}") from error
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

    def diff(self, left: str, right: str):
        _validate_branch_space([self.get(left), self.get(right)], "diff")
        left_map = self._records(left)
        right_map = self._records(right)
        left_keys = set(left_map)
        right_keys = set(right_map)
        added = sorted(right_keys - left_keys)
        removed = sorted(left_keys - right_keys)
        changed = []
        for key in sorted(left_keys & right_keys):
            left_vector, left_payload = left_map[key]
            right_vector, right_payload = right_map[key]
            vector_changed = left_vector != right_vector
            payload_changed = not json_equal(left_payload, right_payload)
            if vector_changed or payload_changed:
                changed.append(
                    {
                        "key": key,
                        "vector_changed": vector_changed,
                        "payload_changed": payload_changed,
                    }
                )
        return {
            "left": left,
            "right": right,
            "added": added,
            "removed": removed,
            "changed": changed,
            "counts": {
                "left": len(left_map),
                "right": len(right_map),
                "added": len(added),
                "removed": len(removed),
                "changed": len(changed),
            },
        }

    def merge(
        self,
        base: str,
        left: str,
        right: str,
        target: str,
        *,
        message: str | None = None,
        strategy: str = "fail",
    ):
        if strategy not in ("fail", "left", "right"):
            raise ValueError("strategy must be fail, left, or right")
        self._check_name(target)
        if (self.root / "branches" / target).exists():
            raise FileExistsError(f"branch already exists: {target}")
        base_entry = self.get(base)
        left_entry = self.get(left)
        right_entry = self.get(right)
        if len({base_entry["dim"], left_entry["dim"], right_entry["dim"]}) != 1:
            raise ValueError("cannot merge branches with different dimensions")
        merge_space = _validate_branch_space(
            [base_entry, left_entry, right_entry], "merge"
        )
        base_map = self._records(base)
        left_map = self._records(left)
        right_map = self._records(right)
        merged = {}
        conflicts = []
        for key in sorted(set(base_map) | set(left_map) | set(right_map)):
            original = base_map.get(key)
            mine = left_map.get(key)
            theirs = right_map.get(key)
            if _record_equal(mine, theirs):
                if mine is not None:
                    merged[key] = mine
            elif _record_equal(mine, original):
                if theirs is not None:
                    merged[key] = theirs
            elif _record_equal(theirs, original):
                if mine is not None:
                    merged[key] = mine
            else:
                conflicts.append(
                    {
                        "key": key,
                        "base": original is not None,
                        "left": mine is not None,
                        "right": theirs is not None,
                    }
                )
                if strategy == "left" and mine is not None:
                    merged[key] = mine
                elif strategy == "right" and theirs is not None:
                    merged[key] = theirs
        if conflicts and strategy == "fail":
            raise MergeConflict(conflicts)
        base_snapshot = self.root / "branches" / base / base_entry["snapshot"]
        from .db import MyceliumDB

        temporary = self.root / "branches" / f".{target}.merge-{os.getpid()}"
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        merged_path = temporary / "merged.myc"
        try:
            database = MyceliumDB.restore(
                base_snapshot, merged_path, overwrite=True, dim=base_entry["dim"]
            )
            try:
                removed = [key for key in base_map if key not in merged]
                if removed:
                    database.delete_many(removed)
                put_keys = []
                put_vectors = []
                put_payloads = []
                for key, (vector_bytes, payload) in merged.items():
                    if not _record_equal(
                        base_map.get(key), (vector_bytes, payload)
                    ):
                        put_keys.append(key)
                        put_vectors.append(
                            np.frombuffer(vector_bytes, dtype=float)
                        )
                        put_payloads.append(clone_payload(payload))
                if put_keys:
                    database.put_many(put_keys, put_vectors, put_payloads)
            finally:
                database.close()
            sha256 = _sha256_file(merged_path)
            size = merged_path.stat().st_size
            manifest = {
                "format": FORMAT,
                "name": target,
                "parent": left,
                "parents": [left, right],
                "merged_from": base,
                "strategy": strategy,
                "conflicts": [item["key"] for item in conflicts],
                "created": datetime.now(timezone.utc).isoformat(),
                "snapshot": "snapshot.myc",
                "sha256": sha256,
                "bytes": size,
                "count": len(merged),
                "dim": base_entry["dim"],
                "space": merge_space,
                "lane": base_entry.get("lane"),
                "message": message,
            }
            self._publish(target, merged_path, manifest)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        return {"branch": manifest, "conflicts": conflicts, "applied": len(merged)}

    def checkout(self, name: str, target, overwrite: bool = False):
        from .db import MyceliumDB

        entry = self.get(name)
        snapshot = self.root / "branches" / name / entry["snapshot"]
        options = {"dim": entry.get("dim")}
        if entry.get("space") is not None:
            options["space"] = entry["space"]
        database = MyceliumDB.restore(
            snapshot, target, overwrite=overwrite, **options
        )
        self.set_head(name)
        return database

    def delete(self, name: str, *, force: bool = False):
        entry = self.get(name)
        if not force and self.head() == name:
            raise ValueError(f"cannot delete HEAD branch without force: {name}")
        shutil.rmtree(self.root / "branches" / name)
        fsync_directory(self.root / "branches")
        if self.head() == name:
            (self.root / "HEAD").unlink(missing_ok=True)
            fsync_directory(self.root)
        return entry

    def gc(self, keep: int = 10):
        if isinstance(keep, bool) or not isinstance(keep, int) or keep < 0:
            raise ValueError("keep must be a non-negative integer")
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

    def _records(self, name: str):
        from .store.kv import MyceliumKV

        entry = self.get(name)
        path = self.root / "branches" / name / entry["snapshot"]
        # Branch snapshots are immutable. Read them without a lock sidecar so
        # diff/merge works on read-only archives and leaves no files behind.
        store = MyceliumKV.load(
            path,
            repair_wal=False,
            auto_flush=False,
            log=False,
            fsync=False,
        )
        if store._vectors is None:
            records = store.items()
        else:
            records = zip(store._keys, store._vectors, store._payloads)
        # Store vectors as immutable float64 bytes so diff/merge compare in C
        # and do not keep one tuple of Python floats per coordinate.
        return {
            key: (np.asarray(vector, dtype=float).tobytes(), payload)
            for key, vector, payload in records
        }

    def _publish(self, name: str, source: Path, manifest: dict):
        directory = self.root / "branches" / name
        temporary = self.root / "branches" / f".{name}.tmp-{os.getpid()}"
        shutil.rmtree(temporary, ignore_errors=True)
        temporary.mkdir(parents=True)
        try:
            os.replace(source, temporary / "snapshot.myc")
            _write_json(temporary / "branch.json", manifest)
            fsync_directory(temporary)
            os.replace(temporary, directory)
            fsync_directory(directory.parent)
        except Exception:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        if self.head() is None:
            self.set_head(name)
        return manifest

    def _read(self, directory: Path):
        manifest_path = directory / "branch.json"
        if manifest_path.is_symlink():
            raise ValueError(f"branch {directory.name} has a symlinked manifest")
        try:
            manifest = json.loads(
                manifest_path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError(f"cannot read branch {directory.name}: {error}") from error
        if not isinstance(manifest, dict):
            raise ValueError(f"branch {directory.name} manifest is not an object")
        if manifest.get("format") != FORMAT:
            raise ValueError(f"branch {directory.name} has an unknown format")
        if manifest.get("name") != directory.name:
            raise ValueError(f"branch {directory.name} has a mismatched name")
        snapshot_name = manifest.get("snapshot", "")
        if not isinstance(snapshot_name, str) or not NAME_PATTERN.fullmatch(snapshot_name):
            raise ValueError(f"branch {directory.name} has an unsafe snapshot path")
        snapshot = directory / snapshot_name
        if snapshot.is_symlink():
            raise ValueError(f"branch {directory.name} has a symlinked snapshot")
        if not snapshot.is_file():
            raise ValueError(f"branch {directory.name} is missing its snapshot")
        actual = _sha256_file(snapshot)
        space = manifest.get("space")
        if space is not None and (not isinstance(space, str) or not space):
            raise ValueError(
                f"branch {directory.name} has an invalid vector space"
            )
        if actual != manifest.get("sha256"):
            raise ValueError(f"branch {directory.name} snapshot checksum mismatch")
        return manifest

    @staticmethod
    def _check_name(name: str):
        if not isinstance(name, str) or not NAME_PATTERN.fullmatch(name):
            raise ValueError(f"invalid branch name: {name!r}")


def _copy_with_sha256(source: Path, target: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with source.open("rb") as reader, target.open("wb") as writer:
        for block in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(block)
            size += len(block)
            writer.write(block)
        writer.flush()
        os.fsync(writer.fileno())
    return digest.hexdigest(), size


def _write_text(path: Path, text: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def _write_json(path: Path, data: dict):
    _write_text(
        path,
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False),
    )


def _record_equal(left, right) -> bool:
    if left is None or right is None:
        return left is None and right is None
    return left[0] == right[0] and json_equal(left[1], right[1])


def _validate_branch_space(entries, action: str) -> str | None:
    known = {
        entry.get("space")
        for entry in entries
        if entry.get("space") is not None
    }
    if len(known) > 1:
        raise ValueError(
            f"cannot {action} branches with different vector spaces: "
            + ", ".join(sorted(known))
        )
    return next(iter(known), None)
