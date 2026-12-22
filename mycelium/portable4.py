"""`MYCS4` section-directory portable snapshots.

`MYCS3` keeps one compressed manifest followed by one codes blob. That is
compact, but a reader that wants one record must read the whole manifest and
know where every code lives. `MYCS4` keeps the same packed code bytes and adds
a fixed header, a directory of independently checksummed sections, and an
offset index for keys and payloads.

The layout is specified in ``docs/FORMAT_PLAN.md``. This module is the Python
writer and reader; Node readers live in
``integrations/vant/lib/mycelium-snapshot.js`` and
``integrations/vant/lib/mycelium-range.js``.
"""

from __future__ import annotations

import hashlib
import json
import math
import mmap
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

MAGIC = b"MYCS4\n"
HEADER_SIZE = 64
HEADER_VERSION = 1
ENTRY_SIZE = 32

SECTION_MANIFEST = 1
SECTION_RECORD_INDEX = 2
SECTION_KEY_BLOB = 3
SECTION_PAYLOAD_BLOB = 4
SECTION_CODES = 5
SECTION_LANE_SPEC = 6
SECTION_PAYLOAD_INDEX = 256
REQUIRED_SECTIONS = (
    SECTION_MANIFEST,
    SECTION_RECORD_INDEX,
    SECTION_KEY_BLOB,
    SECTION_PAYLOAD_BLOB,
    SECTION_CODES,
)


class RangeSource(Protocol):
    """The byte-range surface a local file, HTTP object, or browser needs."""

    def size(self) -> int: ...

    def read(self, offset: int, length: int) -> bytes: ...


class BytesRangeSource:
    def __init__(self, data: bytes):
        self.data = bytes(data)

    def size(self) -> int:
        return len(self.data)

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0 or offset + length > len(self.data):
            raise ValueError("range is outside the snapshot")
        return self.data[offset : offset + length]


class FileRangeSource:
    def __init__(self, path):
        self.path = Path(path)
        self._size = self.path.stat().st_size

    def size(self) -> int:
        return self._size

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0 or offset + length > self._size:
            raise ValueError("range is outside the snapshot")
        with open(self.path, "rb") as handle:
            handle.seek(offset)
            return handle.read(length)


class MMapRangeSource:
    """Read-only memory-mapped range source for a local snapshot file."""

    def __init__(self, path):
        self.path = Path(path)
        self._size = self.path.stat().st_size
        self._closed = False
        if self._size:
            with open(self.path, "rb") as handle:
                self._map = mmap.mmap(
                    handle.fileno(), 0, access=mmap.ACCESS_READ
                )
        else:
            self._map = None

    def size(self) -> int:
        return self._size

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or length < 0 or offset + length > self._size:
            raise ValueError("range is outside the snapshot")
        if length == 0:
            return b""
        if self._closed or self._map is None:
            raise ValueError("snapshot is closed")
        return self._map[offset : offset + length]

    def view(self, offset: int, length: int):
        if offset < 0 or length < 0 or offset + length > self._size:
            raise ValueError("range is outside the snapshot")
        if self._closed or self._map is None:
            raise ValueError("snapshot is closed")
        return memoryview(self._map)[offset : offset + length]

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._map is not None:
            self._map.close()
            self._map = None

    def __enter__(self) -> "MMapRangeSource":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


@dataclass(frozen=True)
class Section:
    section_id: int
    offset: int
    length: int
    crc32: int
    flags: int = 0


@dataclass(frozen=True)
class Header:
    section_count: int
    file_length: int
    directory_offset: int
    directory_length: int
    flags: int
    sections: dict[int, Section]

    def section(self, section_id: int) -> Section:
        try:
            return self.sections[section_id]
        except KeyError:
            raise ValueError(f"MYCS4 snapshot is missing section {section_id}") from None


def _reject_constant(value: str):
    raise ValueError(f"MYCS4 manifest has a non-finite number: {value}")


def _canonical_number(value: float) -> str:
    if value == 0:
        return "0"
    try:
        number = float(value)
    except (OverflowError, ValueError) as error:
        raise ValueError("canonical JSON number is too large") from error
    if not math.isfinite(number):
        raise ValueError("canonical JSON cannot hold a non-finite number")
    text = format(number, ".17e")
    mantissa, exponent = text.split("e")
    mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{mantissa}e{int(exponent):+d}"


def canonical_json(value) -> str:
    """A stable subset that Python and Node can both reproduce.

    Manifest hashes need a number form that does not depend on the language's
    float printer. Integers stay integers; floats use a normalized 16-digit
    exponent form.
    """
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _canonical_number(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(item) for item in value) + "]"
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise ValueError("canonical JSON object keys must be strings")
        items = []
        for key in sorted(value):
            items.append(
                json.dumps(key, ensure_ascii=False) + ":" + canonical_json(value[key])
            )
        return "{" + ",".join(items) + "}"
    raise ValueError(f"unsupported canonical JSON value: {type(value).__name__}")


def content_hash(manifest: dict) -> str:
    """Hash a manifest without its hash and volatile timestamps."""
    body = {
        key: value
        for key, value in manifest.items()
        if key not in {"content_hash", "created", "updated"}
    }
    return hashlib.sha256(canonical_json(body).encode("utf-8")).hexdigest()


def _u16(value: int) -> bytes:
    return struct.pack("<H", value)


def _u32(value: int) -> bytes:
    return struct.pack("<I", value)


def _u64(value: int) -> bytes:
    return struct.pack("<Q", value)


def _pad8(length: int) -> int:
    return (-length) % 8


def build_snapshot(
    manifest: dict,
    keys,
    payloads,
    codes,
    payload_index: bytes | None = None,
) -> bytes:
    """Build a complete ``MYCS4`` file from already-encoded records."""
    keys = [str(key) for key in keys]
    payloads = list(payloads)
    codes = [bytes(code) for code in codes]
    if len(keys) != len(payloads) or len(keys) != len(codes):
        raise ValueError("keys, payloads, and codes must have the same length")
    if int(manifest.get("count", len(keys))) != len(keys):
        raise ValueError("manifest count does not match the record count")
    code_nbytes = int(manifest["code_nbytes"])
    if any(len(code) != code_nbytes for code in codes):
        raise ValueError("every code must match manifest code_nbytes")

    key_offsets = [0]
    key_bytes = bytearray()
    for key in keys:
        encoded = key.encode("utf-8")
        key_bytes.extend(encoded)
        key_offsets.append(len(key_bytes))

    payload_offsets = [0]
    payload_bytes = bytearray()
    for payload in payloads:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        payload_bytes.extend(encoded)
        payload_offsets.append(len(payload_bytes))

    record_index = bytearray()
    for key_offset, payload_offset in zip(key_offsets, payload_offsets):
        record_index.extend(struct.pack("<QQ", key_offset, payload_offset))

    file_manifest = dict(manifest)
    file_manifest["version"] = 4
    file_manifest.pop("keys", None)
    file_manifest.pop("payloads", None)
    file_manifest.pop("content_hash", None)
    file_manifest["content_hash"] = content_hash(file_manifest)
    manifest_bytes = json.dumps(
        file_manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    sections = [
        (SECTION_MANIFEST, manifest_bytes),
        (SECTION_RECORD_INDEX, bytes(record_index)),
        (SECTION_KEY_BLOB, bytes(key_bytes)),
        (SECTION_PAYLOAD_BLOB, bytes(payload_bytes)),
        (SECTION_CODES, b"".join(codes)),
    ]
    lane_spec = manifest.get("lane_spec")
    if lane_spec is not None:
        lane_bytes = json.dumps(
            lane_spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        sections.append((SECTION_LANE_SPEC, lane_bytes))
    if payload_index is not None:
        sections.append((SECTION_PAYLOAD_INDEX, bytes(payload_index)))

    sections.sort(key=lambda item: item[0])
    directory_length = len(sections) * ENTRY_SIZE
    cursor = HEADER_SIZE + directory_length
    entries = []
    chunks = []
    for section_id, payload in sections:
        padding = _pad8(cursor)
        if padding:
            chunks.append(b"\x00" * padding)
            cursor += padding
        entries.append(
            (section_id, cursor, len(payload), zlib.crc32(payload) & 0xFFFFFFFF)
        )
        chunks.append(payload)
        cursor += len(payload)
    file_length = cursor
    directory = b"".join(
        struct.pack("<IIQQII", section_id, 0, offset, length, crc, 0)
        for section_id, offset, length, crc in entries
    )
    header_prefix = (
        MAGIC
        + _u16(HEADER_VERSION)
        + _u16(0)
        + _u16(HEADER_SIZE)
        + _u32(len(sections))
        + _u64(file_length)
        + _u64(HEADER_SIZE)
        + _u32(directory_length)
    )
    header = header_prefix + _u32(zlib.crc32(header_prefix) & 0xFFFFFFFF) + b"\x00" * 24
    if len(header) != HEADER_SIZE:
        raise AssertionError("MYCS4 header size changed")
    return header + directory + b"".join(chunks)


def read_header(source) -> Header:
    if not hasattr(source, "read"):
        source = (
            BytesRangeSource(source)
            if isinstance(source, (bytes, bytearray, memoryview))
            else FileRangeSource(source)
        )
    if source.size() < HEADER_SIZE:
        raise ValueError("truncated MYCS4 snapshot header")
    raw = source.read(0, HEADER_SIZE)
    if raw[: len(MAGIC)] != MAGIC:
        raise ValueError("not a MYCS4 snapshot")
    version, flags, header_size = struct.unpack("<HHH", raw[6:12])
    if version != HEADER_VERSION:
        raise ValueError(f"unsupported MYCS4 header version: {version}")
    if flags != 0:
        raise ValueError(f"unsupported MYCS4 flags: {flags}")
    if header_size != HEADER_SIZE:
        raise ValueError(f"unsupported MYCS4 header size: {header_size}")
    section_count = struct.unpack("<I", raw[12:16])[0]
    file_length, directory_offset = struct.unpack("<QQ", raw[16:32])
    directory_length = struct.unpack("<I", raw[32:36])[0]
    header_crc = struct.unpack("<I", raw[36:40])[0]
    if zlib.crc32(raw[:36]) & 0xFFFFFFFF != header_crc:
        raise ValueError("MYCS4 header checksum mismatch")
    if any(raw[40:HEADER_SIZE]):
        raise ValueError("MYCS4 header reserved bytes are not zero")
    if directory_offset != HEADER_SIZE:
        raise ValueError("MYCS4 directory must follow the header")
    if directory_length != section_count * ENTRY_SIZE:
        raise ValueError("MYCS4 directory length does not match section count")
    if file_length != source.size():
        raise ValueError("MYCS4 file length does not match the file")
    if section_count < len(REQUIRED_SECTIONS):
        raise ValueError("MYCS4 snapshot has too few sections")
    directory = source.read(directory_offset, directory_length)
    sections: dict[int, Section] = {}
    previous_id = -1
    previous_end = HEADER_SIZE + directory_length
    for index in range(section_count):
        chunk = directory[index * ENTRY_SIZE : (index + 1) * ENTRY_SIZE]
        if len(chunk) != ENTRY_SIZE:
            raise ValueError("truncated MYCS4 directory")
        section_id, section_flags, offset, length, crc, reserved = struct.unpack(
            "<IIQQII", chunk
        )
        if section_id <= previous_id:
            raise ValueError("MYCS4 sections are not sorted by id")
        previous_id = section_id
        if section_flags != 0 or reserved != 0:
            raise ValueError("MYCS4 section flags or reserved bytes are not zero")
        if offset < previous_end:
            raise ValueError("MYCS4 sections overlap or start before the directory")
        if offset % 8:
            raise ValueError("MYCS4 sections must be 8-byte aligned")
        if offset + length > file_length:
            raise ValueError("MYCS4 section runs past the end of the file")
        sections[section_id] = Section(section_id, offset, length, crc, section_flags)
        previous_end = offset + length
    for section_id in REQUIRED_SECTIONS:
        if section_id not in sections:
            raise ValueError(f"MYCS4 snapshot is missing required section {section_id}")
    return Header(
        section_count,
        file_length,
        directory_offset,
        directory_length,
        flags,
        sections,
    )


def read_section(source, header: Header, section_id: int, verify: bool = True) -> bytes:
    section = header.section(section_id)
    payload = source.read(section.offset, section.length)
    if len(payload) != section.length:
        raise ValueError(f"truncated MYCS4 section {section_id}")
    if verify and zlib.crc32(payload) & 0xFFFFFFFF != section.crc32:
        raise ValueError(f"MYCS4 section {section_id} checksum mismatch")
    return payload


def _decode_records(manifest: dict, header: Header, source) -> tuple[list[str], list]:
    count = int(manifest["count"])
    index = read_section(source, header, SECTION_RECORD_INDEX)
    if len(index) != (count + 1) * 16:
        raise ValueError("MYCS4 record index has the wrong length")
    offsets = [struct.unpack_from("<QQ", index, item * 16) for item in range(count + 1)]
    key_blob = read_section(source, header, SECTION_KEY_BLOB)
    payload_blob = read_section(source, header, SECTION_PAYLOAD_BLOB)
    if offsets[0] != (0, 0):
        raise ValueError("MYCS4 record index must start at zero")
    if offsets[-1] != (len(key_blob), len(payload_blob)):
        raise ValueError("MYCS4 record index does not cover the blobs")
    for (key_start, payload_start), (key_end, payload_end) in zip(offsets, offsets[1:]):
        if key_start > key_end or key_end > len(key_blob):
            raise ValueError("MYCS4 key offsets are invalid")
        if payload_start > payload_end or payload_end > len(payload_blob):
            raise ValueError("MYCS4 payload offsets are invalid")
    keys = [
        key_blob[offsets[index][0] : offsets[index + 1][0]].decode("utf-8")
        for index in range(count)
    ]
    payloads = []
    for index in range(count):
        raw = payload_blob[offsets[index][1] : offsets[index + 1][1]]
        payloads.append(json.loads(raw.decode("utf-8"), parse_constant=_reject_constant) if raw else None)
    return keys, payloads


def _validate_manifest(manifest) -> dict:
    if not isinstance(manifest, dict):
        raise ValueError("MYCS4 manifest must be an object")
    if manifest.get("version") != 4:
        raise ValueError("MYCS4 manifest version is not 4")
    for field in ("dim", "count", "code_nbytes"):
        value = manifest.get(field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"MYCS4 manifest {field} must be an integer")
        if (field == "count" and value < 0) or (field != "count" and value <= 0):
            raise ValueError(f"MYCS4 manifest {field} is out of range")
    return manifest


def _range_source(source):
    if hasattr(source, "read"):
        return source
    if isinstance(source, (bytes, bytearray, memoryview)):
        return BytesRangeSource(source)
    return FileRangeSource(source)


def _verify_section_crc(source, header: Header, section_id: int) -> None:
    section = header.section(section_id)
    view = getattr(source, "view", None)
    if view is not None:
        with view(section.offset, section.length) as data:
            crc = zlib.crc32(data) & 0xFFFFFFFF
    else:
        payload = source.read(section.offset, section.length)
        if len(payload) != section.length:
            raise ValueError(f"truncated MYCS4 section {section_id}")
        crc = zlib.crc32(payload) & 0xFFFFFFFF
    if crc != section.crc32:
        raise ValueError(f"MYCS4 section {section_id} checksum mismatch")


def inspect_snapshot(source) -> tuple[dict, Header, list[str]]:
    """Validate a MYCS4 snapshot without keeping payloads, codes, or vectors.

    The header, manifest, section CRCs, record ranges, keys, and strict JSON
    payloads are checked. The caller gets the manifest, header, and keys; the
    other sections stay on the range source so local mmap reads can decode one
    record at a time.
    """
    source = _range_source(source)
    header = read_header(source)
    manifest_bytes = read_section(source, header, SECTION_MANIFEST)
    manifest = json.loads(
        manifest_bytes.decode("utf-8"), parse_constant=_reject_constant
    )
    _validate_manifest(manifest)
    if manifest.get("content_hash") != content_hash(manifest):
        raise ValueError("MYCS4 manifest content hash mismatch")
    count = int(manifest["count"])
    code_nbytes = int(manifest["code_nbytes"])
    index_section = header.section(SECTION_RECORD_INDEX)
    key_section = header.section(SECTION_KEY_BLOB)
    payload_section = header.section(SECTION_PAYLOAD_BLOB)
    code_section = header.section(SECTION_CODES)
    if index_section.length != (count + 1) * 16:
        raise ValueError("MYCS4 record index has the wrong length")
    if code_section.length != count * code_nbytes:
        raise ValueError("MYCS4 codes length does not match the manifest")
    for section_id in (
        SECTION_RECORD_INDEX,
        SECTION_KEY_BLOB,
        SECTION_PAYLOAD_BLOB,
        SECTION_CODES,
    ):
        _verify_section_crc(source, header, section_id)
    index = read_section(source, header, SECTION_RECORD_INDEX, verify=False)
    if struct.unpack_from("<QQ", index, 0) != (0, 0):
        raise ValueError("MYCS4 record index must start at zero")
    keys: list[str] = []
    seen: set[str] = set()
    key_start = payload_start = 0
    for position in range(count):
        key_end, payload_end = struct.unpack_from(
            "<QQ", index, (position + 1) * 16
        )
        if key_start > key_end or key_end > key_section.length:
            raise ValueError("MYCS4 key offsets are invalid")
        if payload_start > payload_end or payload_end > payload_section.length:
            raise ValueError("MYCS4 payload offsets are invalid")
        key_raw = source.read(
            key_section.offset + key_start, key_end - key_start
        )
        if len(key_raw) != key_end - key_start:
            raise ValueError("truncated MYCS4 record key")
        key = key_raw.decode("utf-8")
        if key in seen:
            raise ValueError("MYCS4 keys must be unique")
        seen.add(key)
        keys.append(key)
        payload_raw = source.read(
            payload_section.offset + payload_start,
            payload_end - payload_start,
        )
        if len(payload_raw) != payload_end - payload_start:
            raise ValueError("truncated MYCS4 record payload")
        if payload_raw:
            json.loads(
                payload_raw.decode("utf-8"),
                parse_constant=_reject_constant,
            )
        key_start = key_end
        payload_start = payload_end
    if key_start != key_section.length or payload_start != payload_section.length:
        raise ValueError("MYCS4 record index does not cover the blobs")
    return manifest, header, keys


def parse_snapshot(source) -> tuple[dict, bytes]:
    """Read every section, verify it, and return the manifest and codes."""
    source = _range_source(source)
    header = read_header(source)
    manifest_bytes = read_section(source, header, SECTION_MANIFEST)
    manifest = json.loads(manifest_bytes.decode("utf-8"), parse_constant=_reject_constant)
    _validate_manifest(manifest)
    if manifest.get("content_hash") != content_hash(manifest):
        raise ValueError("MYCS4 manifest content hash mismatch")
    keys, payloads = _decode_records(manifest, header, source)
    if len(keys) != int(manifest["count"]):
        raise ValueError("MYCS4 record count does not match the manifest")
    if len(set(keys)) != len(keys):
        raise ValueError("MYCS4 keys must be unique")
    codes = read_section(source, header, SECTION_CODES)
    code_nbytes = int(manifest["code_nbytes"])
    if len(codes) != int(manifest["count"]) * code_nbytes:
        raise ValueError("MYCS4 codes length does not match the manifest")
    manifest = dict(manifest)
    manifest["keys"] = keys
    manifest["payloads"] = payloads
    return manifest, codes


def read_manifest(source) -> dict:
    return parse_snapshot(source)[0]


def read_record(source, index: int, verify_sections: bool = False):
    """Read one key, payload, and code without loading the other records."""
    if not hasattr(source, "read"):
        source = (
            BytesRangeSource(source)
            if isinstance(source, (bytes, bytearray, memoryview))
            else FileRangeSource(source)
        )
    header = read_header(source)
    manifest = json.loads(read_section(source, header, SECTION_MANIFEST).decode("utf-8"), parse_constant=_reject_constant)
    _validate_manifest(manifest)
    if manifest.get("content_hash") != content_hash(manifest):
        raise ValueError("MYCS4 manifest content hash mismatch")
    count = int(manifest["count"])
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError("record index must be an integer")
    if index < 0 or index >= count:
        raise IndexError(f"record index {index} is outside 0..{count - 1}")
    index_section = header.section(SECTION_RECORD_INDEX)
    if index_section.length != (count + 1) * 16:
        raise ValueError("MYCS4 record index has the wrong length")
    record = source.read(index_section.offset + index * 16, 16)
    next_record = source.read(index_section.offset + (index + 1) * 16, 16)
    if len(record) != 16 or len(next_record) != 16:
        raise ValueError("truncated MYCS4 record index")
    key_start, payload_start = struct.unpack("<QQ", record)
    key_end, payload_end = struct.unpack("<QQ", next_record)
    key_section = header.section(SECTION_KEY_BLOB)
    payload_section = header.section(SECTION_PAYLOAD_BLOB)
    if (
        key_start > key_end
        or key_end > key_section.length
        or payload_start > payload_end
        or payload_end > payload_section.length
    ):
        raise ValueError("MYCS4 record offsets are outside the blobs")
    key_raw = source.read(key_section.offset + key_start, key_end - key_start)
    if len(key_raw) != key_end - key_start:
        raise ValueError("truncated MYCS4 record key")
    payload_raw = source.read(
        payload_section.offset + payload_start, payload_end - payload_start
    )
    if len(payload_raw) != payload_end - payload_start:
        raise ValueError("truncated MYCS4 record payload")
    key = key_raw.decode("utf-8")
    payload = json.loads(payload_raw.decode("utf-8"), parse_constant=_reject_constant) if payload_raw else None
    code_section = header.section(SECTION_CODES)
    code_nbytes = int(manifest["code_nbytes"])
    if code_section.length != count * code_nbytes:
        raise ValueError("MYCS4 codes length does not match the manifest")
    code = source.read(
        code_section.offset + index * code_nbytes,
        code_nbytes,
    )
    if len(code) != code_nbytes:
        raise ValueError("truncated MYCS4 record code")
    if verify_sections:
        for section_id in (SECTION_MANIFEST, SECTION_RECORD_INDEX, SECTION_KEY_BLOB,
                           SECTION_PAYLOAD_BLOB, SECTION_CODES):
            read_section(source, header, section_id)
        if manifest.get("content_hash") != content_hash(manifest):
            raise ValueError("MYCS4 manifest content hash mismatch")
    return key, payload, code


def write_snapshot(
    path,
    manifest: dict,
    keys,
    payloads,
    codes,
    fsync: bool = True,
    payload_index: bytes | None = None,
) -> dict:
    data = build_snapshot(manifest, keys, payloads, codes, payload_index=payload_index)
    from .portable import _atomic_write

    _atomic_write(Path(path), data, fsync)
    return {
        "path": str(path),
        "format": "MYCS4",
        "compressed": False,
        "checksum": "crc32+sha256",
        "durable": fsync,
        "count": int(manifest["count"]),
        "dim": int(manifest["dim"]),
        "file_bytes": len(data),
    }
