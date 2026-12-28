"""Read and append ``MYCD3`` delta journals; read legacy ``MYCD1``/``MYCD2``.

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

from ..jsonutil import PayloadNotJSONError, validate_payload

MAGIC = b"MYCD3\n"
MAGIC_V2 = b"MYCD2\n"
MAGIC_V1 = b"MYCD1\n"


def _reject_constant(value: str):
    raise ValueError(f"delta payload has a non-finite number: {value}")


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
        if not key:
            raise ValueError("delta record has an empty key")
        offset += key_length
        if payload_length:
            try:
                payload = json.loads(
                    raw[offset : offset + payload_length].decode("utf-8"),
                    parse_constant=_reject_constant,
                )
            except RecursionError:
                raise ValueError(
                    "delta payload JSON is nested too deeply"
                ) from None
        else:
            payload = None
        offset += payload_length
        vector = None
        if dim:
            vector = np.frombuffer(raw[offset : offset + dim * 4], dtype="<f4").astype(
                float
            )
            if not np.all(np.isfinite(vector)):
                raise ValueError("delta vector contains a non-finite number")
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
    if isinstance(record.op, bool) or record.op not in (1, 2):
        raise ValueError(f"unknown delta operation: {record.op}")
    if not isinstance(record.key, str) or not record.key:
        raise ValueError("delta record needs a non-empty string key")
    if record.op == 1 and record.vector is None:
        raise ValueError("delta put needs a vector")
    key = record.key.encode("utf-8")
    if len(key) > 0xFFFF:
        raise ValueError("delta key is too long")
    if record.op == 2:
        payload = b""
        vector = b""
        dim = 0
    else:
        try:
            payload_value = validate_payload(
                record.payload if record.payload is not None else {},
                f"payload for {record.key!r}",
            )
        except PayloadNotJSONError as error:
            raise PayloadNotJSONError(
                f"delta payload for {record.key!r} is not JSON compliant: {error}"
            ) from error
        payload = json.dumps(
            payload_value,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        vector_array = np.asarray(record.vector, dtype="<f4").reshape(-1)
        if not np.all(np.isfinite(vector_array)):
            raise ValueError("delta vector must contain finite values")
        vector = vector_array.tobytes()
        dim = len(vector_array)
    if len(payload) > 0xFFFFFFFF:
        raise ValueError("delta payload is too long")
    if dim > 0xFFFFFFFF:
        raise ValueError("delta vector is too long")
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
    original_size = 0 if created else path.stat().st_size
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0)
    descriptor = os.open(path, flags, 0o644)
    try:
        written = 0
        while written < len(data):
            chunk = os.write(descriptor, data[written:])
            if chunk <= 0:
                raise OSError("delta journal write made no progress")
            written += chunk
        if fsync:
            os.fsync(descriptor)
    except BaseException:
        # Restore the exact pre-append length so a failed write cannot leave
        # a torn frame that blocks every later replay.
        try:
            os.ftruncate(descriptor, original_size)
            if fsync:
                try:
                    os.fsync(descriptor)
                except OSError:
                    pass
        except OSError:
            pass
        raise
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
