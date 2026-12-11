"""Read Node ``MYCD1``/``MYCD2``/``MYCD3`` delta journals.

The journal is append-only. ``MYCD3`` records carry an operation byte, a CRC32
trailer, and either a float32 vector (put) or no body (tombstone).
"""

from __future__ import annotations

import binascii
import json
import os
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MAGIC = b"MYCD3\n"
MAGIC_V2 = b"MYCD2\n"
MAGIC_V1 = b"MYCD1\n"


@dataclass(frozen=True)
class DeltaRecord:
    op: int
    key: str
    vector: np.ndarray | None
    payload: dict | None


@dataclass(frozen=True)
class DeltaJournal:
    version: int
    records: tuple[DeltaRecord, ...]
    nbytes: int
    deletes: int
    duplicates: int = 0
    duplicate_records: int = 0


def _duplicate_counts(records) -> tuple[int, int]:
    counts: dict[str, int] = {}
    for record in records:
        counts[record.key] = counts.get(record.key, 0) + 1
    repeated = [count for count in counts.values() if count > 1]
    return len(repeated), sum(count - 1 for count in repeated)


def _read_delta(path) -> DeltaJournal:
    raw = Path(path).read_bytes()
    if not raw:
        return DeltaJournal(version=3, records=(), nbytes=0, deletes=0)
    if raw.startswith(MAGIC):
        version = 3
    elif raw.startswith(MAGIC_V2):
        version = 2
    elif raw.startswith(MAGIC_V1):
        version = 1
    else:
        raise ValueError("not a mycelium delta journal")

    records: list[DeltaRecord] = []
    offset = 6
    while offset < len(raw):
        record_start = offset
        if version == 3:
            if offset + 11 > len(raw):
                raise ValueError("truncated mycelium delta journal")
            op, key_length, payload_length, dim = struct.unpack_from(
                "<BHII", raw, offset
            )
            header_length_bytes = 11
            if op not in (1, 2):
                raise ValueError(f"unknown delta operation: {op}")
        else:
            if offset + 10 > len(raw):
                raise ValueError("truncated mycelium delta journal")
            op = 1
            key_length, payload_length, dim = struct.unpack_from("<HII", raw, offset)
            header_length_bytes = 10

        record_end = (
            offset + header_length_bytes + key_length + payload_length + dim * 4
        )
        if record_end > len(raw):
            raise ValueError("truncated mycelium delta journal")
        if version >= 2:
            if record_end + 4 > len(raw):
                raise ValueError("truncated mycelium delta journal")
            expected = struct.unpack_from("<I", raw, record_end)[0]
            actual = binascii.crc32(raw[record_start:record_end]) & 0xFFFFFFFF
            if expected != actual:
                raise ValueError("mycelium delta checksum mismatch")

        offset += header_length_bytes
        key = raw[offset : offset + key_length].decode("utf-8")
        offset += key_length
        payload = (
            json.loads(raw[offset : offset + payload_length].decode("utf-8"))
            if payload_length
            else None
        )
        offset += payload_length
        vector = None
        if dim:
            vector = np.frombuffer(raw[offset : offset + dim * 4], dtype="<f4").astype(
                float
            )
        offset = record_end + (4 if version >= 2 else 0)
        records.append(DeltaRecord(op=op, key=key, vector=vector, payload=payload))

    duplicates, duplicate_records = _duplicate_counts(records)
    return DeltaJournal(
        version=version,
        records=tuple(records),
        nbytes=len(raw),
        deletes=sum(1 for record in records if record.op == 2),
        duplicates=duplicates,
        duplicate_records=duplicate_records,
    )


def _encode_record(record: DeltaRecord) -> bytes:
    key = record.key.encode("utf-8")
    if record.op == 2:
        payload = b""
        vector = b""
        dim = 0
    else:
        payload = json.dumps(record.payload or {}, separators=(",", ":")).encode("utf-8")
        vector = np.asarray(record.vector, dtype="<f4").tobytes()
        dim = len(record.vector)
    header = struct.pack("<BHII", record.op, len(key), len(payload), dim)
    body = header + key + payload + vector
    return body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)


def append_delta(path, records, fsync: bool = True) -> DeltaJournal:
    """Append MYCD3 records, creating the header on a new journal."""
    path = Path(path)
    created = not path.exists() or path.stat().st_size == 0
    if not created:
        with path.open("rb") as handle:
            header = handle.read(6)
        if header in (MAGIC_V1, MAGIC_V2):
            raise ValueError("legacy delta journal: compact before appending")
        if header != MAGIC:
            raise ValueError("not a mycelium delta journal")
    records = tuple(records)
    payloads = ([MAGIC] if created else []) + [_encode_record(record) for record in records]
    data = b"".join(payloads)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        written = 0
        while written < len(data):
            written += os.write(descriptor, data[written:])
        if fsync:
            os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if fsync and created:
        try:
            directory = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except OSError:
            pass
    duplicates, duplicate_records = _duplicate_counts(records)
    return DeltaJournal(
        version=3,
        records=records,
        nbytes=path.stat().st_size,
        deletes=sum(1 for record in records if record.op == 2),
        duplicates=duplicates,
        duplicate_records=duplicate_records,
    )


def read_delta(path) -> DeltaJournal:
    return _read_delta(path)
