"""Append-only JSONL change feed for local Mycelium writes.

The feed is opt-in: open a database with ``change_log=True`` (or a path) and
every public put/delete/batch records a sequence-numbered event. Consumers read
with an exclusive ``after`` cursor or a durable per-consumer checkpoint. The
feed can rotate into checksummed segments and verify them. It is still a local
audit/tail feed with one writer, not a replicated log.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from .jsonutil import PayloadNotJSONError, validate_payload

MANIFEST_FORMAT = "mycelium-changefeed-segments@1"
_SEGMENT_RE = re.compile(r"\.(\d{6})$")
_CONSUMER_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def _reject_constant(value: str):
    raise ValueError(f"change feed JSON has a non-finite number: {value}")


class ChangeFeed:
    def __init__(
        self,
        path,
        *,
        fsync: bool = True,
        rotate_bytes: int | None = None,
        rotate_records: int | None = None,
    ):
        self.path = Path(path)
        self.fsync = fsync
        self.rotate_bytes = _positive_int_or_none(rotate_bytes, "rotate_bytes")
        self.rotate_records = _positive_int_or_none(rotate_records, "rotate_records")
        self.manifest_path = self.path.with_name(self.path.name + ".manifest.json")
        self.checkpoint_dir = self.path.with_name(self.path.name + ".checkpoints")
        self._active_seq_signature = None
        self._active_seq_value = None
        self._active_records = 0
        self._seq = self._last_sequence()

    def append(self, operations) -> list[dict]:
        operations = list(operations)
        if not operations:
            return []
        self._maybe_rotate()
        records = []
        seq = self._seq
        for position, operation in enumerate(operations):
            if not isinstance(operation, Mapping):
                raise TypeError(f"operation {position} must be a mapping")
            key = operation.get("key")
            if not isinstance(key, str) or not key:
                raise ValueError(f"operation {position} needs a non-empty string key")
            seq += 1
            name = operation.get("op")
            if name == "put":
                vector = np.asarray(operation.get("vector"), dtype=float).tolist()
                try:
                    payload = validate_payload(
                        operation.get("payload"), f"payload for {key!r}"
                    )
                except PayloadNotJSONError as error:
                    if "finite JSON number" in str(error):
                        raise ValueError(
                            f"payload for {key!r} is not JSON compliant: {error}"
                        ) from error
                    raise
                record = {
                    "seq": seq,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "op": "put",
                    "key": key,
                    "vector": vector,
                    "payload": payload,
                }
            elif name == "delete":
                record = {
                    "seq": seq,
                    "created": datetime.now(timezone.utc).isoformat(),
                    "op": "delete",
                    "key": key,
                }
            else:
                raise ValueError(f"unknown change operation: {name!r}")
            records.append(record)
        lines = [
            json.dumps(
                record,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            + "\n"
            for record in records
        ]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.exists()
        original_size = self.path.stat().st_size if existed else 0
        handle = self.path.open("a", encoding="utf-8")
        try:
            handle.writelines(lines)
            handle.flush()
            if self.fsync:
                os.fsync(handle.fileno())
        except BaseException:
            # A partial JSONL append must not poison later reads.
            try:
                handle.close()
            except OSError:
                pass
            try:
                if not existed and original_size == 0:
                    self.path.unlink(missing_ok=True)
                else:
                    with self.path.open("r+b") as rollback:
                        rollback.truncate(original_size)
                        rollback.flush()
                        if self.fsync:
                            try:
                                os.fsync(rollback.fileno())
                            except OSError:
                                pass
            except OSError:
                pass
            raise
        else:
            handle.close()
        self._seq = seq
        self._active_records += len(records)
        stat = self.path.stat()
        self._active_seq_signature = (stat.st_size, stat.st_mtime_ns)
        self._active_seq_value = seq
        return records

    def read(self, after: int = 0, limit: int = 100) -> list[dict]:
        if isinstance(after, bool) or not isinstance(after, int) or after < 0:
            raise ValueError("after must be a non-negative integer")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be positive")
        manifest = self._recover_orphans()
        records = []
        for segment in manifest["segments"]:
            if int(segment.get("last_seq", 0)) <= after:
                continue
            path = self.path.with_name(segment["name"])
            if not path.exists():
                raise ValueError(f"change feed segment is missing: {segment['name']}")
            for record in self._iter_records(path):
                if record.get("seq", 0) > after:
                    records.append(record)
                    if len(records) >= limit:
                        return records
        if self.path.exists():
            for record in self._iter_records(self.path):
                if record.get("seq", 0) > after:
                    records.append(record)
                    if len(records) >= limit:
                        return records
        return records

    def tail(self, limit: int = 100) -> list[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ValueError("limit must be positive")
        return self.read(0, limit=10**9)[-limit:]

    def stats(self) -> dict:
        manifest = self._recover_orphans()
        segments = manifest["segments"]
        checkpoints = (
            len(list(self.checkpoint_dir.glob("*.json")))
            if self.checkpoint_dir.exists()
            else 0
        )
        return {
            "path": str(self.path),
            "last_seq": self._last_sequence(),
            "bytes": self.path.stat().st_size if self.path.exists() else 0,
            "segments": len(segments),
            "rotated_bytes": sum(int(segment.get("bytes", 0)) for segment in segments),
            "checkpoints": checkpoints,
        }

    def verify(self) -> dict:
        """Recompute segment checksums and sequence continuity."""
        manifest = self._manifest()
        errors = []
        segments = []
        last_seq = 0
        for segment in manifest["segments"]:
            name = segment.get("name")
            entry = {"name": name, "ok": True}
            path = self.path.with_name(name) if name else None
            if path is None or not path.exists():
                entry["ok"] = False
                errors.append(f"missing segment: {name}")
                segments.append(entry)
                continue
            scan = self._scan(path)
            entry.update(
                records=scan["records"],
                first_seq=scan["first_seq"],
                last_seq=scan["last_seq"],
                bytes=scan["bytes"],
                sequence_ok=scan["sequence_ok"],
                sha256_ok=self._sha256(path) == segment.get("sha256"),
            )
            if not entry["sha256_ok"]:
                entry["ok"] = False
                errors.append(f"sha256 mismatch: {name}")
            if not scan["sequence_ok"]:
                entry["ok"] = False
                for problem in scan["sequence_errors"]:
                    errors.append(f"sequence issue in {name}: {problem}")
            for field in ("records", "first_seq", "last_seq", "bytes"):
                if segment.get(field) != scan[field]:
                    entry["ok"] = False
                    errors.append(f"{field} mismatch: {name}")
            if (
                scan["first_seq"] is not None
                and last_seq
                and scan["first_seq"] != last_seq + 1
            ):
                entry["ok"] = False
                errors.append(f"sequence gap before {name}")
            last_seq = max(last_seq, scan["last_seq"])
            segments.append(entry)

        for orphan in self._orphan_paths():
            errors.append(f"unmanifested segment: {orphan.name}")
            segments.append({"name": orphan.name, "ok": False, "orphan": True})

        active = None
        if self.path.exists():
            scan = self._scan(self.path)
            active = {
                "records": scan["records"],
                "first_seq": scan["first_seq"],
                "last_seq": scan["last_seq"],
                "bytes": scan["bytes"],
                "sequence_ok": scan["sequence_ok"],
                "sha256": self._sha256(self.path),
                "ok": True,
            }
            if (
                scan["first_seq"] is not None
                and last_seq
                and scan["first_seq"] != last_seq + 1
            ):
                active["ok"] = False
                errors.append("sequence gap before active segment")
            if not scan["sequence_ok"]:
                active["ok"] = False
                for problem in scan["sequence_errors"]:
                    errors.append(f"sequence issue in active segment: {problem}")
            last_seq = max(last_seq, scan["last_seq"])

        checkpoints = []
        if self.checkpoint_dir.exists():
            for path in sorted(self.checkpoint_dir.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
                    seq = data["seq"]
                    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                        raise ValueError("seq must be a non-negative integer")
                    ok = seq <= last_seq
                    checkpoints.append(
                        {
                            "consumer": data.get("consumer", path.stem),
                            "seq": seq,
                            "ok": ok,
                        }
                    )
                    if not ok:
                        errors.append(
                            f"checkpoint {path.stem} is beyond last_seq {last_seq}"
                        )
                except Exception as error:
                    errors.append(f"checkpoint {path.name} is invalid: {error}")
                    checkpoints.append({"consumer": path.stem, "ok": False})

        return {
            "ok": not errors,
            "path": str(self.path),
            "segments": segments,
            "active": active,
            "checkpoints": checkpoints,
            "last_seq": last_seq,
            "errors": errors,
        }

    def rebuild_manifest(self) -> dict:
        """Rebuild the segment manifest from the files on disk."""
        segments = []
        for path in sorted(self._segment_paths()):
            segments.append(self._segment_entry(path, self._segment_index(path.name)))
        segments.sort(key=lambda segment: segment.get("index", 0))
        manifest = {"format": MANIFEST_FORMAT, "segments": segments}
        self._save_manifest(manifest)
        return manifest

    def prune(self, keep_segments: int) -> dict:
        """Delete the oldest rotated segments, keeping ``keep_segments``."""
        if (
            isinstance(keep_segments, bool)
            or not isinstance(keep_segments, int)
            or keep_segments < 0
        ):
            raise ValueError("keep_segments must be a non-negative integer")
        manifest = self._recover_orphans()
        segments = sorted(
            manifest["segments"], key=lambda segment: segment.get("index", 0)
        )
        cut = max(0, len(segments) - keep_segments)
        removed = segments[:cut]
        for segment in removed:
            try:
                self.path.with_name(segment["name"]).unlink()
            except FileNotFoundError:
                pass
        manifest["segments"] = segments[cut:]
        self._save_manifest(manifest)
        return {
            "removed": [segment["name"] for segment in removed],
            "kept": [segment["name"] for segment in manifest["segments"]],
        }

    def get_checkpoint(self, consumer: str) -> dict | None:
        path = self._consumer_path(consumer)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError(f"cannot read checkpoint {consumer!r}: {error}") from error
        if not isinstance(data, dict):
            raise ValueError(f"checkpoint {consumer!r} must be an object")
        seq = data.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError(f"checkpoint {consumer!r} has an invalid seq")
        return {
            "consumer": data.get("consumer", consumer),
            "seq": seq,
            "updated": data.get("updated"),
        }

    def set_checkpoint(self, consumer: str, seq: int) -> dict:
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError("seq must be a non-negative integer")
        path = self._consumer_path(consumer)
        payload = {
            "consumer": consumer,
            "seq": seq,
            "updated": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_write_json(path, payload, fsync=self.fsync)
        return payload

    def read_new(
        self, consumer: str, limit: int = 100, *, advance: bool = True
    ) -> list[dict]:
        checkpoint = self.get_checkpoint(consumer)
        after = checkpoint["seq"] if checkpoint else 0
        records = self.read(after=after, limit=limit)
        if advance and records:
            self.set_checkpoint(consumer, records[-1]["seq"])
        return records

    def follow(
        self,
        consumer: str,
        *,
        interval: float = 1.0,
        limit: int = 100,
        max_batches: int | None = None,
        max_polls: int | None = None,
        advance: bool = True,
        stop=None,
    ):
        """Yield batches of new events until a bound or ``stop()`` is true."""
        if interval < 0:
            raise ValueError("interval must be non-negative")
        batches = 0
        polls = 0
        while True:
            if stop is not None and stop():
                return
            records = self.read_new(consumer, limit=limit, advance=advance)
            if records:
                yield records
                batches += 1
                if max_batches is not None and batches >= max_batches:
                    return
            polls += 1
            if max_polls is not None and polls >= max_polls:
                return
            if interval:
                time.sleep(interval)

    def _maybe_rotate(self) -> None:
        if self.rotate_bytes is None and self.rotate_records is None:
            return
        if not self.path.exists():
            return
        if (
            self.rotate_bytes is not None
            and self.path.stat().st_size >= self.rotate_bytes
        ):
            self._rotate()
            return
        if (
            self.rotate_records is not None
            and self._active_records >= self.rotate_records
        ):
            self._rotate()

    def _rotate(self) -> dict | None:
        if not self.path.exists():
            return None
        manifest = self._recover_orphans()
        index = max(
            (int(segment.get("index", 0)) for segment in manifest["segments"]),
            default=0,
        ) + 1
        target = self._segment_path(index)
        os.replace(self.path, target)
        entry = self._segment_entry(target, index)
        manifest["segments"].append(entry)
        manifest["segments"].sort(key=lambda segment: segment.get("index", 0))
        self._save_manifest(manifest)
        self._fsync_dir()
        self._active_records = 0
        self._active_seq_signature = None
        self._active_seq_value = None
        return entry

    def _manifest(self) -> dict:
        if self.manifest_path.is_symlink():
            raise ValueError("change feed manifest is a symlink")
        if not self.manifest_path.exists():
            return {"format": MANIFEST_FORMAT, "segments": []}
        try:
            data = json.loads(self.manifest_path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
        except (OSError, ValueError, RecursionError) as error:
            raise ValueError(f"cannot read change feed manifest: {error}") from error
        if not isinstance(data, dict) or data.get("format") != MANIFEST_FORMAT:
            raise ValueError("unsupported change feed manifest")
        segments = data.get("segments")
        if not isinstance(segments, list):
            raise ValueError("change feed manifest segments must be a list")
        for segment in segments:
            if not isinstance(segment, dict):
                raise ValueError("change feed manifest segment must be an object")
            name = segment.get("name")
            if (
                not isinstance(name, str)
                or Path(name).name != name
                or not name.startswith(self.path.name + ".")
                or not _SEGMENT_RE.search(name)
            ):
                raise ValueError(f"unsafe change feed segment name: {name!r}")
            index = segment.get("index", 0)
            if isinstance(index, bool) or not isinstance(index, int) or index < 0:
                raise ValueError("change feed manifest segment index must be an integer")
            segment["index"] = index
            for field, minimum in (("last_seq", 0), ("records", 0), ("bytes", 0)):
                if field not in segment:
                    continue
                value = segment[field]
                if (
                    isinstance(value, bool)
                    or not isinstance(value, int)
                    or value < minimum
                ):
                    raise ValueError(
                        f"change feed manifest segment {field} must be an integer"
                    )
            if "first_seq" in segment and segment["first_seq"] is not None:
                first = segment["first_seq"]
                if isinstance(first, bool) or not isinstance(first, int) or first < 0:
                    raise ValueError(
                        "change feed manifest segment first_seq must be an integer"
                    )
        segments.sort(key=lambda segment: segment["index"])
        return data

    def _save_manifest(self, manifest: dict) -> None:
        _atomic_write_json(self.manifest_path, manifest, fsync=self.fsync)

    def _recover_orphans(self) -> dict:
        manifest = self._manifest()
        if not self.path.parent.exists():
            return manifest
        known = {segment["name"] for segment in manifest["segments"]}
        orphans = [
            path
            for path in sorted(self._segment_paths())
            if path.name not in known
        ]
        if not orphans:
            return manifest
        for path in orphans:
            manifest["segments"].append(
                self._segment_entry(path, self._segment_index(path.name))
            )
        manifest["segments"].sort(key=lambda segment: segment.get("index", 0))
        self._save_manifest(manifest)
        return manifest

    def _orphan_paths(self) -> list[Path]:
        if not self.path.parent.exists():
            return []
        known = {segment["name"] for segment in self._manifest()["segments"]}
        return [
            path
            for path in sorted(self._segment_paths())
            if path.name not in known
        ]

    def _segment_paths(self) -> list[Path]:
        if not self.path.parent.exists():
            return []
        return list(
            self.path.parent.glob(f"{self.path.name}.[0-9][0-9][0-9][0-9][0-9][0-9]")
        )

    def _segment_path(self, index: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{index:06d}")

    def _segment_index(self, name: str) -> int:
        match = _SEGMENT_RE.search(name)
        return int(match.group(1)) if match else 0

    def _segment_entry(self, path: Path, index: int) -> dict:
        scan = self._scan(path)
        return {
            "name": path.name,
            "index": index,
            "first_seq": scan["first_seq"],
            "last_seq": scan["last_seq"],
            "records": scan["records"],
            "bytes": scan["bytes"],
            "sha256": self._sha256(path),
        }

    def _scan(self, path: Path) -> dict:
        if not path.exists():
            return {
                "first_seq": None,
                "last_seq": 0,
                "records": 0,
                "bytes": 0,
                "sequence_ok": True,
                "sequence_errors": [],
            }
        first_seq = None
        last_seq = 0
        records = 0
        expected = None
        sequence_errors = []
        for record in self._iter_records(path):
            seq = record.get("seq")
            if isinstance(seq, bool) or not isinstance(seq, int):
                raise ValueError(f"invalid change feed seq in {path.name}")
            if first_seq is None:
                first_seq = seq
            if expected is not None and seq != expected:
                sequence_errors.append(f"expected seq {expected}, found {seq}")
            expected = seq + 1
            if seq > last_seq:
                last_seq = seq
            records += 1
        return {
            "first_seq": first_seq,
            "last_seq": last_seq,
            "records": records,
            "bytes": path.stat().st_size,
            "sequence_ok": not sequence_errors,
            "sequence_errors": sequence_errors,
        }

    def _iter_records(self, path: Path):
        try:
            with path.open("r", encoding="utf-8") as handle:
                for number, line in enumerate(handle, 1):
                    if line.isspace():
                        continue
                    try:
                        record = json.loads(line, parse_constant=_reject_constant)
                    except json.JSONDecodeError as error:
                        raise ValueError(
                            f"change feed line {number} is not JSON: {error.msg}"
                        ) from error
                    except RecursionError:
                        raise ValueError(
                            f"change feed line {number} is not JSON: nested too deeply"
                        ) from None
                    if not isinstance(record, dict):
                        raise ValueError(
                            f"change feed line {number} is not an object"
                        )
                    seq = record.get("seq")
                    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
                        raise ValueError(
                            f"change feed line {number} has an invalid seq"
                        )
                    yield record
        except UnicodeDecodeError as error:
            raise ValueError(f"change feed is not valid UTF-8: {error}") from error

    def _consumer_path(self, consumer: str) -> Path:
        if not isinstance(consumer, str) or not _CONSUMER_RE.fullmatch(consumer):
            raise ValueError("consumer must match [A-Za-z0-9._-]+")
        return self.checkpoint_dir / f"{consumer}.json"

    def _last_sequence(self) -> int:
        last = 0
        manifest = self._manifest()
        for segment in manifest["segments"]:
            last = max(last, int(segment.get("last_seq", 0)))
        known = {segment["name"] for segment in manifest["segments"]}
        for path in self._segment_paths():
            if path.name not in known:
                last = max(last, self._scan(path)["last_seq"])
        if self.path.exists():
            stat = self.path.stat()
            signature = (stat.st_size, stat.st_mtime_ns)
            if (
                self._active_seq_signature == signature
                and self._active_seq_value is not None
            ):
                last = max(last, self._active_seq_value)
            else:
                scan = self._scan(self.path)
                last = max(last, scan["last_seq"])
                self._active_seq_signature = signature
                self._active_seq_value = scan["last_seq"]
                self._active_records = scan["records"]
        return last

    def _sha256(self, path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def _fsync_dir(self) -> None:
        if not self.fsync:
            return
        try:
            descriptor = os.open(self.path.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def _positive_int_or_none(value, name: str):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _atomic_write_json(path: Path, payload: dict, *, fsync: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    data = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ) + "\n"
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    if fsync:
        try:
            descriptor = os.open(path.parent, os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
