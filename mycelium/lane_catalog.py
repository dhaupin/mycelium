"""Local, data-only catalog for public and private lanes.

A catalog is two directories: ``private/`` and ``public/``. Each lane is one
directory named by its lane id and contains ``lane.json`` with the ``LaneSpec``,
its canonical hash, and optional metadata. Reads check private first, then
public. Release writes the public copy and removes the private directory; it
never touches a database or exports a snapshot by itself.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .store.lane_scope import PRIVATE, PUBLIC, normalize_visibility
from .store.lane_spec import LaneSpec

FORMAT = "mycelium-lane@1"
READ_ORDER = (PRIVATE, PUBLIC)


def _reject_constant(value: str):
    raise ValueError(f"lane manifest has a non-finite number: {value}")


@dataclass(frozen=True)
class LaneEntry:
    lane_id: str
    spec: LaneSpec
    path: Path
    metadata: dict

    @property
    def visibility(self) -> str:
        return self.spec.visibility

    @property
    def spec_hash(self) -> str:
        return self.spec.spec_hash()

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "lane_id": self.lane_id,
            "spec_hash": self.spec_hash,
            "spec": self.spec.to_dict(),
            "visibility": self.visibility,
            "metadata": self.metadata,
            "path": str(self.path),
        }


class LaneCatalog:
    def __init__(self, root):
        self.root = Path(root)
        self.roots = {
            PRIVATE: self.root / PRIVATE,
            PUBLIC: self.root / PUBLIC,
        }

    def _lane_dir(self, visibility: str, lane_id: str) -> Path:
        self._check_lane_id(lane_id)
        return self.roots[normalize_visibility(visibility)] / lane_id

    @staticmethod
    def _check_lane_id(lane_id: str) -> None:
        if not lane_id or Path(lane_id).name != lane_id or lane_id.startswith("."):
            raise ValueError(f"invalid lane id: {lane_id!r}")

    def add(self, spec: LaneSpec, metadata: dict | None = None, *, overwrite=False) -> LaneEntry:
        if not isinstance(spec, LaneSpec):
            raise TypeError("spec must be a LaneSpec")
        if metadata is not None and not isinstance(metadata, dict):
            raise TypeError("metadata must be an object")
        lane_id = spec.lane_id()
        directory = self._lane_dir(spec.visibility, lane_id)
        if directory.is_symlink():
            raise ValueError(f"lane directory is a symlink: {lane_id}")
        if directory.exists() and not overwrite:
            raise FileExistsError(f"lane already exists: {lane_id}")
        record = {
            "format": FORMAT,
            "lane_id": lane_id,
            "spec_hash": spec.spec_hash(),
            "spec": spec.to_dict(),
            "visibility": spec.visibility,
            "metadata": dict(metadata or {}),
        }
        directory.mkdir(parents=True, exist_ok=True)
        _write_json(directory / "lane.json", record)
        return LaneEntry(lane_id, spec, directory, record["metadata"])

    def list(self, visibility: str | None = None) -> list[LaneEntry]:
        scopes = READ_ORDER if visibility is None else (normalize_visibility(visibility),)
        entries: list[LaneEntry] = []
        seen: set[str] = set()
        for scope in scopes:
            root = self.roots[scope]
            if not root.is_dir():
                continue
            for child in sorted(root.iterdir(), key=lambda item: item.name):
                if not child.is_dir() or child.is_symlink():
                    continue
                entry = self._read(child, scope)
                if entry.lane_id in seen:
                    continue
                seen.add(entry.lane_id)
                entries.append(entry)
        return entries

    def get(self, lane_id: str) -> LaneEntry | None:
        self._check_lane_id(lane_id)
        for scope in READ_ORDER:
            directory = self.roots[scope] / lane_id
            if directory.is_symlink():
                raise ValueError(f"lane directory is a symlink: {lane_id}")
            if directory.is_dir():
                return self._read(directory, scope)
        return None

    def release(self, lane_id: str, metadata: dict | None = None) -> LaneEntry:
        entry = self.get(lane_id)
        if entry is None:
            raise KeyError(lane_id)
        if entry.visibility != PRIVATE:
            raise ValueError(f"lane is already public: {lane_id}")
        if metadata is not None and not isinstance(metadata, dict):
            raise TypeError("metadata must be an object")
        public_spec = entry.spec.release()
        released_id = public_spec.lane_id()
        target = self._lane_dir(PUBLIC, released_id)
        if target.is_symlink():
            raise ValueError(f"lane directory is a symlink: {released_id}")
        if target.exists():
            raise FileExistsError(f"public lane already exists: {released_id}")
        released_metadata = dict(entry.metadata)
        released_metadata.update(metadata or {})
        released_metadata["released_from"] = entry.lane_id
        record = {
            "format": FORMAT,
            "lane_id": released_id,
            "spec_hash": public_spec.spec_hash(),
            "spec": public_spec.to_dict(),
            "visibility": PUBLIC,
            "metadata": released_metadata,
        }
        target.mkdir(parents=True, exist_ok=True)
        try:
            _write_json(target / "lane.json", record)
            shutil.rmtree(entry.path)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        return LaneEntry(released_id, public_spec, target, released_metadata)

    def remove(self, lane_id: str) -> LaneEntry:
        entry = self.get(lane_id)
        if entry is None:
            raise KeyError(lane_id)
        shutil.rmtree(entry.path)
        return entry

    def stats(self) -> dict:
        return {
            "root": str(self.root),
            "private": len(self.list(PRIVATE)),
            "public": len(self.list(PUBLIC)),
        }

    def _read(self, directory: Path, expected_visibility: str) -> LaneEntry:
        path = directory / "lane.json"
        if path.is_symlink():
            raise ValueError(f"lane {directory.name} has a symlinked manifest")
        try:
            record = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
        except (OSError, json.JSONDecodeError) as error:
            raise ValueError(f"cannot read lane {directory.name}: {error}") from error
        if not isinstance(record, dict) or record.get("format") != FORMAT:
            raise ValueError(f"lane {directory.name} has an unknown format")
        spec = LaneSpec.from_dict(record.get("spec") or {})
        lane_id = str(record.get("lane_id", ""))
        if lane_id != directory.name or spec.lane_id() != lane_id:
            raise ValueError(f"lane {directory.name} has a mismatched id")
        if spec.visibility != expected_visibility:
            raise ValueError(
                f"lane {directory.name} says {spec.visibility} but lives in "
                f"{expected_visibility}/"
            )
        if record.get("spec_hash") != spec.spec_hash():
            raise ValueError(f"lane {directory.name} has a mismatched spec hash")
        metadata = record.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise ValueError(f"lane {directory.name} metadata must be an object")
        return LaneEntry(lane_id, spec, directory, metadata)


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False),
        encoding="utf-8",
    )
    os.replace(temporary, path)
