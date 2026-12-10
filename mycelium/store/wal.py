"""Length-prefixed binary write-ahead log.

Frame layout: ``<uint32 body length><body>``. The first body byte is the
operation; the rest is key, payload JSON, and a float32 vector or packed code.
A whole ``put_many`` batch is one frame, so a batch costs one write and one
fsync. Legacy JSON-lines WALs are still read and appended to.
"""

from __future__ import annotations

import base64
import json
import os
import struct
from pathlib import Path
from typing import Iterator

import numpy as np

MAGIC = b"MYCW1\n"

OP_PUT = 1
OP_PUT_MANY = 2
OP_DELETE = 3
OP_PUT_CODE = 4
OP_PUT_MANY_CODE = 5
OP_DELETE_MANY = 6
OP_BATCH = 7

_MAX_FRAME = 1 << 30


class _Reader:
    def __init__(self, body: bytes):
        self.body = body
        self.offset = 0

    def _take(self, size: int) -> bytes:
        end = self.offset + size
        if end > len(self.body):
            raise ValueError("truncated record")
        chunk = self.body[self.offset : end]
        self.offset = end
        return chunk

    def u8(self) -> int:
        return self._take(1)[0]

    def u16(self) -> int:
        return struct.unpack("<H", self._take(2))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self._take(4))[0]

    def key(self) -> str:
        return self._take(self.u16()).decode("utf-8")

    def payload(self):
        return json.loads(self._take(self.u32()).decode("utf-8"))

    def vector(self) -> np.ndarray:
        dim = self.u16()
        return np.frombuffer(self._take(dim * 4), dtype=np.float32).copy()

    def code(self) -> bytes:
        return self._take(self.u16())


def _key(key: str) -> bytes:
    encoded = key.encode("utf-8")
    if len(encoded) > 0xFFFF:
        raise ValueError("key is too long")
    return struct.pack("<H", len(encoded)) + encoded


def _payload(payload) -> bytes:
    encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack("<I", len(encoded)) + encoded


def _vector(vector) -> bytes:
    array = np.asarray(vector, dtype=np.float32).reshape(-1)
    if len(array) > 0xFFFF:
        raise ValueError("vector is too long")
    return struct.pack("<H", len(array)) + array.tobytes()


def _code(code) -> bytes:
    raw = base64.b64decode(code) if isinstance(code, str) else bytes(code)
    if len(raw) > 0xFFFF:
        raise ValueError("code is too long")
    return struct.pack("<H", len(raw)) + raw


def _batch_item(item: dict) -> bytes:
    operation = item["op"]
    if operation == "put":
        return (
            bytes([OP_PUT])
            + _key(item["key"])
            + _payload(item.get("payload"))
            + _vector(item["vector"])
        )
    if operation == "put_code":
        return (
            bytes([OP_PUT_CODE])
            + _key(item["key"])
            + _payload(item.get("payload"))
            + _code(item["code"])
        )
    if operation == "delete":
        return bytes([OP_DELETE]) + _key(item["key"])
    raise ValueError(f"unknown batch operation: {operation}")


def encode_record(record: dict) -> bytes:
    """Encode one record as a length-prefixed frame."""
    operation = record["op"]
    if operation == "put":
        body = (
            bytes([OP_PUT])
            + _key(record["key"])
            + _payload(record.get("payload"))
            + _vector(record["vector"])
        )
    elif operation == "put_many":
        items = record.get("items", [])
        body = (
            bytes([OP_PUT_MANY])
            + struct.pack("<I", len(items))
            + b"".join(
                _key(item["key"])
                + _payload(item.get("payload"))
                + _vector(item["vector"])
                for item in items
            )
        )
    elif operation == "delete":
        body = bytes([OP_DELETE]) + _key(record["key"])
    elif operation == "delete_many":
        keys = record.get("keys", [])
        body = (
            bytes([OP_DELETE_MANY])
            + struct.pack("<I", len(keys))
            + b"".join(_key(key) for key in keys)
        )
    elif operation == "batch":
        items = record.get("items", [])
        body = (
            bytes([OP_BATCH])
            + struct.pack("<I", len(items))
            + b"".join(_batch_item(item) for item in items)
        )
    elif operation == "put_code":
        body = (
            bytes([OP_PUT_CODE])
            + _key(record["key"])
            + _payload(record.get("payload"))
            + _code(record["code"])
        )
    elif operation == "put_many_code":
        items = record.get("items", [])
        body = (
            bytes([OP_PUT_MANY_CODE])
            + struct.pack("<I", len(items))
            + b"".join(
                _key(item["key"])
                + _payload(item.get("payload"))
                + _code(item["code"])
                for item in items
            )
        )
    else:
        raise ValueError(f"unknown WAL operation: {operation}")
    return struct.pack("<I", len(body)) + body


def decode_record(body: bytes) -> dict:
    reader = _Reader(body)
    operation = reader.u8()
    if operation == OP_DELETE:
        return {"op": "delete", "key": reader.key()}
    if operation == OP_DELETE_MANY:
        return {
            "op": "delete_many",
            "keys": [reader.key() for _ in range(reader.u32())],
        }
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
                            "code": base64.b64encode(reader.code()).decode("ascii"),
                            "payload": item_payload,
                        }
                    )
            else:
                raise ValueError(f"unknown batch operation: {item_operation}")
        return {"op": "batch", "items": items}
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
                        "code": base64.b64encode(reader.code()).decode("ascii"),
                        "payload": item_payload,
                    }
                )
        name = "put_many" if operation == OP_PUT_MANY else "put_many_code"
        return {"op": name, "items": items}
    key = reader.key()
    payload = reader.payload()
    if operation == OP_PUT:
        return {
            "op": "put",
            "key": key,
            "vector": reader.vector(),
            "payload": payload,
        }
    if operation == OP_PUT_CODE:
        return {
            "op": "put_code",
            "key": key,
            "code": base64.b64encode(reader.code()).decode("ascii"),
            "payload": payload,
        }
    raise ValueError(f"unknown WAL operation: {operation}")


def _is_legacy(path: Path) -> bool:
    with open(path, "rb") as handle:
        while True:
            byte = handle.read(1)
            if not byte:
                return False
            if not byte.isspace():
                return byte == b"{"


def _truncate(path: Path, offset: int) -> None:
    """Best-effort truncate; read-only media keeps the log as-is."""
    try:
        os.truncate(path, offset)
        handle = os.open(path, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    except OSError:
        pass


def _legacy_records(path: Path, repair: bool = False) -> Iterator[dict]:
    offset = 0
    with open(path, "rb") as handle:
        for line in handle:
            try:
                record = json.loads(line.decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                if repair:
                    _truncate(path, offset)
                return
            offset += len(line)
            yield record


def read_records(path, repair: bool = False) -> Iterator[dict]:
    """Yield complete records, stopping at a truncated or corrupt tail.

    ``repair`` truncates the unreadable tail so a later append starts on a frame
    boundary. Without it, appended frames land after the bad bytes: a torn frame
    can be completed by the next frame's bytes (silent corruption) and the
    reader stops mid-frame, so every later acknowledged write is lost on the
    following crash.
    """
    path = Path(path)
    if not path.exists() or path.stat().st_size == 0:
        return
    if _is_legacy(path):
        yield from _legacy_records(path, repair=repair)
        return
    with open(path, "rb") as handle:
        if handle.read(len(MAGIC)) != MAGIC:
            if repair:
                _truncate(path, 0)
            return
        offset = len(MAGIC)
        while True:
            header = handle.read(4)
            if len(header) < 4:
                if repair and header:
                    _truncate(path, offset)
                return
            length = struct.unpack("<I", header)[0]
            if length > _MAX_FRAME:
                if repair:
                    _truncate(path, offset)
                return
            body = handle.read(length)
            if len(body) < length:
                if repair:
                    _truncate(path, offset)
                return
            try:
                record = decode_record(body)
            except (ValueError, struct.error, json.JSONDecodeError):
                if repair:
                    _truncate(path, offset)
                return
            offset += 4 + length
            yield record


def append_records(path, records, fsync: bool = False) -> None:
    """Append records in one write and at most one fsync."""
    records = list(records)
    if not records:
        return
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size and _is_legacy(path):
        data = "".join(
            json.dumps(record, separators=(",", ":")) + "\n"
            for record in records
        ).encode("utf-8")
        with open(path, "ab") as handle:
            handle.write(data)
            handle.flush()
            if fsync:
                os.fsync(handle.fileno())
        return
    frames = b"".join(encode_record(record) for record in records)
    empty = not path.exists() or path.stat().st_size == 0
    with open(path, "ab") as handle:
        if empty:
            handle.write(MAGIC)
        handle.write(frames)
        handle.flush()
        if fsync:
            os.fsync(handle.fileno())
