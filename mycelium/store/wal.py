"""Length-prefixed binary write-ahead log.

``MYCW2`` frame layout: ``<uint32 body length><uint32 crc32><body>``. The first
body byte is the operation; the rest is key, payload JSON, and a float32 vector
or packed code. A whole ``put_many`` batch is one frame, so a batch costs one
write and one fsync. ``MYCW1`` and legacy JSON-lines WALs are still read; a
``MYCW1`` log is rewritten as ``MYCW2`` on its next append.
"""

from __future__ import annotations

import base64
import json
import math
import os
import struct
import zlib
from pathlib import Path
from typing import Iterator

import numpy as np

from . import native

MAGIC = b"MYCW2\n"
MAGIC_V1 = b"MYCW1\n"

OP_PUT = 1
OP_PUT_MANY = 2
OP_DELETE = 3
OP_PUT_CODE = 4
OP_PUT_MANY_CODE = 5
OP_DELETE_MANY = 6
OP_BATCH = 7

_MAX_FRAME = 1 << 30
_NONE_PAYLOAD = struct.pack("<I", 4) + b"null"
_FAST_READ_LIMIT = 64 * 1024 * 1024
_PACK_U16 = struct.Struct("<H").pack
_EMPTY_VECTOR = _PACK_U16(0)
_FLOAT32 = np.dtype(np.float32)
_SMALL_VECTOR = 64
_PACK_SMALL = {
    count: struct.Struct(f"<{count}f").pack for count in range(0, _SMALL_VECTOR + 1)
}
_ENCODE_STR = json.encoder.encode_basestring_ascii
# ``str`` and the bound ``__repr__`` agree for int and float, and the builtin
# call is cheaper than the method on every payload value.
_FLOAT_REPR = str
_INT_REPR = str
_PAYLOAD_ENCODERS: dict[tuple, object] = {}
_PAYLOAD_ENCODER_LIMIT = 512
_PACK_U32 = struct.Struct("<I").pack
_UNPACK_U16_FROM = struct.Struct("<H").unpack_from
_UNPACK_U32_FROM = struct.Struct("<I").unpack_from
_UNPACK_FRAME = struct.Struct("<II").unpack_from
_UNPACK_FRAME_V1 = struct.Struct("<I").unpack_from


def _reject_constant(value: str):
    raise ValueError(f"WAL payload has a non-finite number: {value}")


def code_bytes(code) -> bytes:
    """Return the raw code for a base64 string or a bytes-like value."""
    return base64.b64decode(code) if isinstance(code, str) else bytes(code)


class _Reader:
    __slots__ = ("body", "offset")

    def __init__(self, body: bytes):
        self.body = body
        self.offset = 0

    def _need(self, size: int) -> int:
        end = self.offset + size
        if end > len(self.body):
            raise ValueError("truncated record")
        return end

    def u8(self) -> int:
        offset = self.offset
        if offset >= len(self.body):
            raise ValueError("truncated record")
        self.offset = offset + 1
        return self.body[offset]

    def u16(self) -> int:
        self._need(2)
        value = _UNPACK_U16_FROM(self.body, self.offset)[0]
        self.offset += 2
        return value

    def u32(self) -> int:
        self._need(4)
        value = _UNPACK_U32_FROM(self.body, self.offset)[0]
        self.offset += 4
        return value

    def key(self) -> str:
        length = self.u16()
        end = self._need(length)
        value = self.body[self.offset : end].decode("utf-8")
        self.offset = end
        return value

    def payload(self):
        length = self.u32()
        end = self._need(length)
        try:
            value = json.loads(
                self.body[self.offset : end].decode("utf-8"),
                parse_constant=_reject_constant,
            )
        except RecursionError:
            raise ValueError("WAL payload JSON is nested too deeply") from None
        self.offset = end
        return value

    def vector(self) -> np.ndarray:
        dim = self.u16()
        end = self._need(dim * 4)
        offset = self.offset
        values = np.frombuffer(
            self.body, dtype=np.float32, count=dim, offset=offset
        ).copy()
        self.offset = end
        if not np.isfinite(values).all():
            raise ValueError("WAL vector contains a non-finite number")
        return values

    def code(self) -> bytes:
        length = self.u16()
        end = self._need(length)
        value = self.body[self.offset : end]
        self.offset = end
        return value


def _write_key(out: bytearray, key: str) -> None:
    encoded = key.encode("utf-8")
    if len(encoded) > 0xFFFF:
        raise ValueError("key is too long")
    out.extend(_PACK_U16(len(encoded)))
    out.extend(encoded)


def _compile_payload_encoder(keys: tuple):
    """Build a flat-JSON writer for one payload key order.

    The result returns ``None`` when a value is not a scalar it can write
    itself, and the caller then falls back to :func:`json.dumps`. That keeps
    nesting, non-string keys, and non-finite floats on the canonical path, so
    the fast lane only ever reproduces bytes the slow lane would have written.
    """
    if not keys:
        return lambda payload: "{}"
    if not all(type(key) is str for key in keys):
        return lambda payload: None
    parts = [
        ("," if position else "{") + _ENCODE_STR(key) + ":"
        for position, key in enumerate(keys)
    ]
    pairs = tuple(zip(parts, keys))

    def encode(payload, _pairs=pairs) -> str | None:
        out: list[str] = []
        append = out.append
        for part, key in _pairs:
            append(part)
            value = payload[key]
            kind = type(value)
            if kind is str:
                append(_ENCODE_STR(value))
            elif kind is int:
                append(_INT_REPR(value))
            elif kind is float:
                if not math.isfinite(value):
                    return None
                append(_FLOAT_REPR(value))
            elif value is None:
                append("null")
            elif kind is bool:
                append("true" if value else "false")
            else:
                return None
        append("}")
        return "".join(out)

    return encode


def _write_payload(out: bytearray, payload) -> None:
    if payload is None:
        out.extend(_NONE_PAYLOAD)
        return
    text = None
    if type(payload) is dict:
        keys = tuple(payload.keys())
        encoder = _PAYLOAD_ENCODERS.get(keys)
        if encoder is None:
            encoder = _compile_payload_encoder(keys)
            if len(_PAYLOAD_ENCODERS) < _PAYLOAD_ENCODER_LIMIT:
                _PAYLOAD_ENCODERS[keys] = encoder
        text = encoder(payload)
    if text is None:
        text = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    encoded = text.encode("utf-8")
    if len(encoded) > 0xFFFFFFFF:
        raise ValueError("payload is too long")
    out.extend(_PACK_U32(len(encoded)))
    out.extend(encoded)


def _write_vector(out: bytearray, vector) -> None:
    if isinstance(vector, np.ndarray):
        size = vector.size
        if size == 0:
            # A vectorless SQL table pays the NumPy dispatches below on every
            # row; the empty frame is the same four bytes they would write.
            out.extend(_EMPTY_VECTOR)
            return
        if size > 0xFFFF:
            raise ValueError("vector is too long")
        if size <= _SMALL_VECTOR:
            # `tolist` reads any float dtype, and packing to `<f` rounds the
            # same way an explicit float32 cast would, so the cast is skipped.
            operator = _PACK_SMALL[size]
            array = vector if vector.ndim == 1 else vector.reshape(-1)
            values = array.tolist()
            if not all(map(math.isfinite, values)):
                raise ValueError("WAL vector contains a non-finite number")
            try:
                raw = operator(*values)
            except OverflowError:
                # A float64 coordinate past the float32 range: the same value
                # the wide path would have stored as ``inf``.
                raise ValueError("WAL vector contains a non-finite number") from None
            out.extend(_PACK_U16(size))
            out.extend(raw)
            return
        array = vector.reshape(-1)
        if array.dtype != _FLOAT32:
            array = array.astype(_FLOAT32, copy=False)
    elif isinstance(vector, (list, tuple)) and not vector:
        out.extend(_EMPTY_VECTOR)
        return
    else:
        array = np.asarray(vector, dtype=_FLOAT32).reshape(-1)
        if len(array) > 0xFFFF:
            raise ValueError("vector is too long")
        if len(array) <= _SMALL_VECTOR:
            values = array.tolist()
            if not all(map(math.isfinite, values)):
                raise ValueError("WAL vector contains a non-finite number")
            out.extend(_PACK_U16(len(values)))
            out.extend(_PACK_SMALL[len(values)](*values))
            return
    if not np.isfinite(array).all():
        raise ValueError("WAL vector contains a non-finite number")
    out.extend(_PACK_U16(len(array)))
    out.extend(array.tobytes())


def _write_code(out: bytearray, code) -> None:
    raw = code_bytes(code)
    if len(raw) > 0xFFFF:
        raise ValueError("code is too long")
    out.extend(_PACK_U16(len(raw)))
    out.extend(raw)


def _jsonable(value):
    """Convert internal bytes and NumPy arrays for a legacy JSON WAL."""
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _frame(body: bytes, version: int) -> bytes:
    if version == 1:
        return struct.pack("<I", len(body)) + body
    if version == 2:
        checksum = zlib.crc32(body) & 0xFFFFFFFF
        return struct.pack("<II", len(body), checksum) + body
    raise ValueError(f"unknown WAL version: {version}")


def _payload_bytes(payload) -> bytes | None:
    """The payload's JSON bytes, or ``None`` for the ``null`` sentinel.

    The payload stays Python's: CPython's escaping and float repr are the bytes
    every existing WAL was written with, so the native row assembler takes them
    ready-made instead of re-implementing that contract.
    """
    if payload is None:
        return None
    encoded = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )
    if len(encoded) > 0xFFFFFFFF:
        raise ValueError("payload is too long")
    return encoded


def _flat_vector(vector):
    """A row's float32 values as one contiguous 1-D array, or ``None``."""
    try:
        return np.ascontiguousarray(np.asarray(vector, dtype=np.float32).reshape(-1))
    except (TypeError, ValueError):
        return None


def _uniform_matrix(vectors):
    """Rows as one C-contiguous matrix, or ``None`` when they are ragged.

    The frame format allows a different width per row; a matrix does not, so a
    ragged (or oddly nested) batch stays on the Python encoder instead of being
    refused. One ``asarray`` over the whole list is what keeps this cheap: a
    per-row conversion costs more than the assembly it feeds.
    """
    try:
        matrix = np.asarray(vectors, dtype=np.float32)
    except (TypeError, ValueError):
        return None
    if matrix.ndim != 2:
        return None
    return np.ascontiguousarray(matrix, dtype=np.float32)


def _payload_blob(payloads) -> bytes:
    """Every payload as ONE JSON array, in row order.

    One ``json.dumps`` call over the whole list costs a fraction of one call
    per row, and the encoder's output for a value does not depend on its
    position, so the native side can cut the elements back out byte-for-byte.
    """
    blob = json.dumps(list(payloads), separators=(",", ":"), allow_nan=False)
    return blob.encode("utf-8")


def _native_frame(record: dict, operation: str, version: int) -> bytes | None:
    """The native frame for a ``put``/``put_many`` record, or ``None``.

    The native lane owns the row assembly (key prefixes, the float32 copy, the
    frame header and its CRC32). Everything else -- ``batch``, the code lanes,
    deletes -- stays on the Python encoder, where a per-row interpreter loop is
    not the bill.
    """
    if not native.supports_wal_encode():
        return None
    if operation == "put":
        vector = _flat_vector(record["vector"])
        if vector is None:
            return None
        return native.wal_put(
            record["key"].encode("utf-8"),
            _payload_bytes(record.get("payload")),
            vector,
            version,
            expected=lambda: _frame(_put_body(record), version),
        )
    if operation == "put_many":
        items = record.get("items", [])
        vectors = _uniform_matrix([item["vector"] for item in items])
        if vectors is None:
            return None
        return native.wal_put_many_json(
            [item["key"].encode("utf-8") for item in items],
            _payload_blob([item.get("payload") for item in items]),
            vectors,
            version,
            expected=lambda: _frame(_put_many_body(items), version),
        )
    return None


def _put_body(record: dict) -> bytes:
    body = bytearray()
    body.append(OP_PUT)
    _write_key(body, record["key"])
    _write_payload(body, record.get("payload"))
    _write_vector(body, record["vector"])
    return bytes(body)


def _put_many_body(items) -> bytes:
    body = bytearray()
    body.append(OP_PUT_MANY)
    body.extend(_PACK_U32(len(items)))
    for item in items:
        _write_key(body, item["key"])
        _write_payload(body, item.get("payload"))
        _write_vector(body, item["vector"])
    return bytes(body)


def encode_record(record: dict, version: int = 2) -> bytes:
    """Encode one record as a length-prefixed frame."""
    operation = record["op"]
    native_frame = _native_frame(record, operation, version)
    if native_frame is not None:
        return native_frame
    body = bytearray()
    if operation == "put":
        body.append(OP_PUT)
        _write_key(body, record["key"])
        _write_payload(body, record.get("payload"))
        _write_vector(body, record["vector"])
    elif operation == "put_many":
        items = record.get("items", [])
        body.append(OP_PUT_MANY)
        body.extend(_PACK_U32(len(items)))
        write_key = _write_key
        write_payload = _write_payload
        write_vector = _write_vector
        for item in items:
            write_key(body, item["key"])
            write_payload(body, item.get("payload"))
            write_vector(body, item["vector"])
    elif operation == "delete":
        body.append(OP_DELETE)
        _write_key(body, record["key"])
    elif operation == "delete_many":
        keys = record.get("keys", [])
        body.append(OP_DELETE_MANY)
        body.extend(_PACK_U32(len(keys)))
        for key in keys:
            _write_key(body, key)
    elif operation == "batch":
        items = record.get("items", [])
        body.append(OP_BATCH)
        body.extend(_PACK_U32(len(items)))
        write_key = _write_key
        write_payload = _write_payload
        write_vector = _write_vector
        write_code = _write_code
        for item in items:
            item_operation = item["op"]
            if item_operation == "put":
                body.append(OP_PUT)
                write_key(body, item["key"])
                write_payload(body, item.get("payload"))
                write_vector(body, item["vector"])
            elif item_operation == "put_code":
                body.append(OP_PUT_CODE)
                write_key(body, item["key"])
                write_payload(body, item.get("payload"))
                write_code(body, item["code"])
            elif item_operation == "delete":
                body.append(OP_DELETE)
                write_key(body, item["key"])
            else:
                raise ValueError(f"unknown batch operation: {item_operation}")
    elif operation == "put_code":
        body.append(OP_PUT_CODE)
        _write_key(body, record["key"])
        _write_payload(body, record.get("payload"))
        _write_code(body, record["code"])
    elif operation == "put_many_code":
        items = record.get("items", [])
        body.append(OP_PUT_MANY_CODE)
        body.extend(_PACK_U32(len(items)))
        write_key = _write_key
        write_payload = _write_payload
        write_code = _write_code
        for item in items:
            write_key(body, item["key"])
            write_payload(body, item.get("payload"))
            write_code(body, item["code"])
    else:
        raise ValueError(f"unknown WAL operation: {operation}")
    return _frame(bytes(body), version)


def decode_record(body: bytes, *, raw_codes: bool = False) -> dict:
    """Decode one frame body.

    ``raw_codes=True`` is the internal replay path: code fields stay as raw
    bytes instead of base64 strings. The default shape and bytes are unchanged
    for public callers and legacy JSON writers.
    """
    reader = _Reader(body)

    def done(record: dict) -> dict:
        if reader.offset != len(body):
            raise ValueError("WAL record has trailing bytes")
        return record

    def decode_code() -> bytes | str:
        raw = reader.code()
        return raw if raw_codes else base64.b64encode(raw).decode("ascii")

    operation = reader.u8()
    if operation == OP_DELETE:
        return done({"op": "delete", "key": reader.key()})
    if operation == OP_DELETE_MANY:
        return done(
            {
                "op": "delete_many",
                "keys": [reader.key() for _ in range(reader.u32())],
            }
        )
    if operation == OP_BATCH:
        items = []
        for _ in range(reader.u32()):
            item_operation = reader.u8()
            if item_operation == OP_DELETE:
                items.append({"op": "delete", "key": reader.key()})
            elif item_operation in (OP_PUT, OP_PUT_CODE):
                item_key = reader.key()
                item_payload = reader.payload()
                if item_operation == OP_PUT:
                    items.append(
                        {
                            "op": "put",
                            "key": item_key,
                            "vector": reader.vector(),
                            "payload": item_payload,
                        }
                    )
                else:
                    items.append(
                        {
                            "op": "put_code",
                            "key": item_key,
                            "code": decode_code(),
                            "payload": item_payload,
                        }
                    )
            else:
                raise ValueError(f"unknown batch operation: {item_operation}")
        return done({"op": "batch", "items": items})
    if operation in (OP_PUT_MANY, OP_PUT_MANY_CODE):
        items = []
        for _ in range(reader.u32()):
            item_key = reader.key()
            item_payload = reader.payload()
            if operation == OP_PUT_MANY:
                items.append(
                    {
                        "key": item_key,
                        "vector": reader.vector(),
                        "payload": item_payload,
                    }
                )
            else:
                items.append(
                    {
                        "key": item_key,
                        "code": decode_code(),
                        "payload": item_payload,
                    }
                )
        name = "put_many" if operation == OP_PUT_MANY else "put_many_code"
        return done({"op": name, "items": items})
    key = reader.key()
    payload = reader.payload()
    if operation == OP_PUT:
        return done(
            {
                "op": "put",
                "key": key,
                "vector": reader.vector(),
                "payload": payload,
            }
        )
    if operation == OP_PUT_CODE:
        return done(
            {
                "op": "put_code",
                "key": key,
                "code": decode_code(),
                "payload": payload,
            }
        )
    raise ValueError(f"unknown WAL operation: {operation}")


def _is_legacy(path: Path) -> bool:
    with open(path, "rb") as handle:
        while True:
            byte = handle.read(1)
            if not byte:
                return False
            if not byte.isspace():
                return byte == b"{"


def _truncate(path: Path, offset: int) -> bool:
    """Best-effort truncate; read-only media keeps the log as-is."""
    try:
        os.truncate(path, offset)
    except OSError:
        return False
    try:
        handle = os.open(path, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    except OSError:
        pass
    return True


_MAX_RESYNC_SCAN = 1 << 20


def _record_keys(record: dict) -> list[str]:
    operation = record.get("op")
    if operation in ("put", "put_code", "delete"):
        return [record["key"]]
    if operation == "delete_many":
        return list(record.get("keys", []))
    if operation in ("put_many", "put_many_code", "batch"):
        return [item["key"] for item in record.get("items", []) if "key" in item]
    return []


def _report_repair(
    report: dict | None,
    removed: int,
    records: list[dict],
    reason: str | None = None,
    deferred: bool = False,
) -> None:
    if report is None:
        return
    keys: list[str] = []
    for record in records:
        keys.extend(_record_keys(record))
    repaired = {
        "truncated_bytes": removed,
        "dropped_frames": len(records),
        "keys": list(dict.fromkeys(keys)),
    }
    if reason is not None:
        repaired["reason"] = reason
    if deferred:
        repaired["deferred"] = True
    report.update(repaired)


def _frame_chain(
    handle, offset: int, end: int, version: int
) -> tuple[list[dict], bool]:
    """Decode consecutive frames from ``offset``; flag whether they reach EOF."""
    header_size = 8 if version == 2 else 4
    records: list[dict] = []
    while offset < end:
        handle.seek(offset)
        header = handle.read(header_size)
        if len(header) < header_size:
            return records, False
        if version == 2:
            length, checksum = struct.unpack("<II", header)
        else:
            length = struct.unpack("<I", header)[0]
            checksum = None
        if length > _MAX_FRAME or offset + header_size + length > end:
            return records, False
        body = handle.read(length)
        if len(body) < length:
            return records, False
        if version == 2 and (zlib.crc32(body) & 0xFFFFFFFF) != checksum:
            return records, False
        try:
            record = decode_record(body)
        except (ValueError, struct.error, json.JSONDecodeError):
            return records, False
        records.append(record)
        offset += header_size + length
    return records, True


def _dropped_tail_records(
    handle, start: int, end: int, version: int
) -> list[dict]:
    """Read intact frames after a damaged frame whose length prefix is unusable.

    The damaged header gives no reliable boundary, so the tail is rescanned for
    the first offset whose frame chain reaches EOF. The scan is bounded; a tail
    larger than ``_MAX_RESYNC_SCAN`` reports the longest chain found.
    """
    best: list[dict] = []
    limit = min(end, start + _MAX_RESYNC_SCAN)
    for candidate in range(start, limit):
        records, reached_end = _frame_chain(handle, candidate, end, version)
        if reached_end:
            return records
        if len(records) > len(best):
            best = records
    return best


def _legacy_records(
    path: Path, repair: bool = False, report: dict | None = None
) -> Iterator[dict]:
    offset = 0
    end = path.stat().st_size
    with open(path, "rb") as handle:
        while True:
            line = handle.readline()
            if not line:
                return
            try:
                record = json.loads(
                    line.decode("utf-8"), parse_constant=_reject_constant
                )
            except (
                json.JSONDecodeError,
                UnicodeDecodeError,
                ValueError,
                RecursionError,
            ):
                record = None
            if not isinstance(record, dict):
                dropped = _legacy_tail(handle) if report is not None else []
                if repair:
                    truncated = _truncate(path, offset)
                    _report_repair(
                        report, end - offset if truncated else 0, dropped
                    )
                else:
                    _report_repair(report, 0, dropped, deferred=True)
                return
            offset += len(line)
            yield record


def _legacy_tail(handle) -> list[dict]:
    records: list[dict] = []
    for candidate in handle.readlines():
        try:
            record = json.loads(
                candidate.decode("utf-8"), parse_constant=_reject_constant
            )
        except (
            json.JSONDecodeError,
            UnicodeDecodeError,
            ValueError,
            RecursionError,
        ):
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def read_records(
    path,
    repair: bool = False,
    report: dict | None = None,
    *,
    raw_codes: bool = False,
) -> Iterator[dict]:
    """Yield complete records, stopping at a truncated or corrupt tail.

    ``repair`` truncates the unreadable tail so a later append starts on a frame
    boundary. Without it, appended frames land after the bad bytes: a torn frame
    can be completed by the next frame's bytes (silent corruption) and the
    reader stops mid-frame, so every later acknowledged write is lost on the
    following crash.

    Pass a ``report`` dict to observe the repair: on truncation it is filled
    with ``truncated_bytes``, ``dropped_frames``, and the ``keys`` named by the
    dropped frames. A ``MYCW2`` checksum failure also records
    ``reason="checksum"``. With ``repair=False`` the same damage is reported
    with ``deferred=True`` and ``truncated_bytes=0``, so a read-only reader
    can fail closed without mutating the log. A clean log leaves the dict
    empty.
    """
    path = Path(path)
    if not path.exists():
        return
    end = path.stat().st_size
    if end == 0:
        return
    with open(path, "rb") as handle:
        magic = handle.read(6)
        if magic == MAGIC_V1:
            version = 1
        elif magic == MAGIC:
            version = 2
        else:
            if _is_legacy(path):
                yield from _legacy_records(path, repair=repair, report=report)
                return
            truncated = _truncate(path, 0) if repair else False
            _report_repair(
                report,
                end if truncated else 0,
                [],
                reason="magic",
                deferred=not repair,
            )
            return
        header_size = 8 if version == 2 else 4
        offset = 6

        def repair_tail(reason: str | None = None) -> None:
            dropped = (
                _dropped_tail_records(handle, offset, end, version)
                if report is not None
                else []
            )
            if not repair:
                _report_repair(report, 0, dropped, reason=reason, deferred=True)
                return
            truncated = _truncate(path, offset)
            _report_repair(
                report,
                end - offset if truncated else 0,
                dropped,
                reason=reason,
            )

        if version == 2 and end <= _FAST_READ_LIMIT:
            raw = magic + handle.read()
            raw_end = len(raw)
            while offset < raw_end:
                if offset + 8 > raw_end:
                    repair_tail()
                    return
                length, checksum = _UNPACK_FRAME(raw, offset)
                body_start = offset + 8
                body_end = body_start + length
                if length > _MAX_FRAME or body_end > raw_end:
                    repair_tail()
                    return
                body = raw[body_start:body_end]
                if (zlib.crc32(body) & 0xFFFFFFFF) != checksum:
                    repair_tail("checksum")
                    return
                try:
                    record = decode_record(body, raw_codes=raw_codes)
                except (ValueError, struct.error, json.JSONDecodeError):
                    repair_tail()
                    return
                offset = body_end
                yield record
            return

        while True:
            header = handle.read(header_size)
            if len(header) < header_size:
                if header:
                    repair_tail()
                return
            if version == 2:
                length, checksum = _UNPACK_FRAME(header, 0)
            else:
                length = _UNPACK_FRAME_V1(header, 0)[0]
                checksum = None
            if length > _MAX_FRAME:
                repair_tail()
                return
            body = handle.read(length)
            if len(body) < length:
                repair_tail()
                return
            if version == 2 and (zlib.crc32(body) & 0xFFFFFFFF) != checksum:
                repair_tail("checksum")
                return
            try:
                record = decode_record(body, raw_codes=raw_codes)
            except (ValueError, struct.error, json.JSONDecodeError):
                repair_tail()
                return
            offset += header_size + length
            yield record


def _replace(path: Path, data: bytes, fsync: bool) -> None:
    temporary = path.with_name(path.name + ".tmp")
    mode = path.stat().st_mode & 0o7777
    try:
        with open(temporary, "wb") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except Exception:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    if fsync:
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass


class WalAppendState:
    """Per-writer facts about one WAL file that do not change between appends.

    The store holds the one-writer lock for its path, so the parent directory
    and the frame magic only need checking once per open. The cached magic is
    trusted only while the file is exactly the length this writer left it: a
    replaced, truncated, or rotated log is re-read and re-detected.
    """

    __slots__ = ("parent_ready", "magic", "size")

    def __init__(self) -> None:
        self.parent_ready = False
        self.magic: bytes | None = None
        self.size: int | None = None


def _append_bytes(
    path: Path, data: bytes, fsync: bool, start: int | None = None
) -> None:
    """Append bytes, rolling the file back if the write or fsync fails."""
    if start is None:
        try:
            start = path.stat().st_size
        except FileNotFoundError:
            start = 0
    try:
        with open(path, "ab") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
    except Exception:
        _truncate(path, start)
        raise


def append_records(path, records, fsync: bool = False, state=None) -> None:
    """Append records in one write and at most one fsync.

    A legacy JSON WAL stays JSON. A ``MYCW1`` WAL is rewritten as ``MYCW2`` on
    its first append so new frames carry checksums; existing records are
    re-encoded into the new format. A failed append is rolled back to its
    previous length so an unacknowledged frame cannot replay later.
    """
    records = list(records)
    if not records:
        return
    path = Path(path)
    if state is None or not state.parent_ready:
        path.parent.mkdir(parents=True, exist_ok=True)
        if state is not None:
            state.parent_ready = True
    try:
        size = path.stat().st_size
    except FileNotFoundError:
        size = 0
    if size:
        magic = None
        if state is not None and state.magic is not None and state.size == size:
            magic = state.magic
        if magic is None:
            with open(path, "rb") as handle:
                magic = handle.read(6)
            if state is not None and magic == MAGIC:
                state.magic = magic
                state.size = size
        if magic not in (MAGIC, MAGIC_V1) and _is_legacy(path):
            data = "".join(
                json.dumps(_jsonable(record), separators=(",", ":"), allow_nan=False)
                + "\n"
                for record in records
            ).encode("utf-8")
            _append_bytes(path, data, fsync, size)
            if state is not None:
                state.magic = None
                state.size = None
            return
        if magic == MAGIC_V1:
            existing = list(read_records(path, repair=False))
            frames = b"".join(
                encode_record(record, version=2) for record in existing + records
            )
            _replace(path, MAGIC + frames, fsync)
            if state is not None:
                state.magic = MAGIC
                state.size = len(MAGIC) + len(frames)
            return
        if magic != MAGIC:
            raise ValueError("unknown WAL magic")
    frames = b"".join(encode_record(record, version=2) for record in records)
    header = MAGIC if size == 0 else b""
    _append_bytes(path, header + frames, fsync, size)
    if state is not None:
        state.magic = MAGIC
        state.size = size + len(header) + len(frames)
