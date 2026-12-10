"""Executable byte layout for the formats under conformance.

This module is the Python side of ``experiments/conformance/README.md``. It is
deliberately independent of the product readers so that a one-byte drift in
either side shows up as a mismatch instead of cancelling out.

Nothing here opens a database or fits a codec; it only frames bytes.
"""

from __future__ import annotations

import hashlib
import struct
import zlib
from pathlib import Path

SNAPSHOT_MAGIC = b"MYCS3\n"
SNAPSHOT_MAGIC_V2 = b"MYCS2\n"
DELTA_MAGIC = b"MYCD3\n"
CHECKSUM_BYTES = 32


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_snapshot(manifest_zlib: bytes, codes: bytes) -> bytes:
    """Assemble a canonical ``MYCS3`` file from frozen parts.

    The compressed manifest is supplied, not produced here: zlib output is
    implementation dependent (see the compressor-drift note in the README), so
    byte-exact envelopes can only be rebuilt from the same compressed bytes.
    """
    body = (
        SNAPSHOT_MAGIC
        + struct.pack("<I", len(manifest_zlib))
        + manifest_zlib
        + struct.pack("<I", len(codes))
        + codes
    )
    return body + hashlib.sha256(body[len(SNAPSHOT_MAGIC) :]).digest()


def split_snapshot(raw: bytes) -> dict:
    """Parse a ``MYCS3`` envelope into its parts and byte offsets."""
    if not raw.startswith(SNAPSHOT_MAGIC):
        raise ValueError("not a mycelium portable snapshot")
    magic_length = len(SNAPSHOT_MAGIC)
    manifest_length = struct.unpack_from("<I", raw, magic_length)[0]
    manifest_start = magic_length + 4
    manifest_end = manifest_start + manifest_length
    if manifest_end + 4 > len(raw):
        raise ValueError("truncated mycelium portable snapshot")
    codes_length = struct.unpack_from("<I", raw, manifest_end)[0]
    codes_start = manifest_end + 4
    codes_end = codes_start + codes_length
    if codes_end + CHECKSUM_BYTES > len(raw):
        raise ValueError("truncated mycelium portable snapshot")
    digest = raw[codes_end : codes_end + CHECKSUM_BYTES]
    expected = hashlib.sha256(raw[magic_length:codes_end]).digest()
    if digest != expected:
        raise ValueError("mycelium portable snapshot checksum mismatch")
    if len(raw) != codes_end + CHECKSUM_BYTES:
        raise ValueError("trailing bytes after mycelium portable snapshot")
    return {
        "manifest_zlib": raw[manifest_start:manifest_end],
        "manifest_bytes": zlib.decompress(raw[manifest_start:manifest_end]),
        "codes": raw[codes_start:codes_end],
        "digest": digest,
        "offsets": {
            "magic": (0, magic_length),
            "manifest_length": (magic_length, manifest_start),
            "manifest": (manifest_start, manifest_end),
            "codes_length": (manifest_end, codes_start),
            "codes": (codes_start, codes_end),
            "checksum": (codes_end, codes_end + CHECKSUM_BYTES),
        },
    }


def manifest_bytes(raw: bytes) -> bytes:
    """Return the inflated manifest JSON bytes for any snapshot variant."""
    if raw.startswith(SNAPSHOT_MAGIC):
        return split_snapshot(raw)["manifest_bytes"]
    for magic, compressed in ((SNAPSHOT_MAGIC_V2, True), (b"MYCS1\n", False)):
        if raw.startswith(magic):
            length = struct.unpack_from("<I", raw, len(magic))[0]
            start = len(magic) + 4
            data = raw[start : start + length]
            return zlib.decompress(data) if compressed else data
    raise ValueError("not a mycelium portable snapshot")


def delta_layout(raw: bytes) -> list[dict]:
    """Return ``MYCD3`` record boundaries without decoding payloads."""
    if not raw.startswith(DELTA_MAGIC):
        raise ValueError("not a mycelium delta journal")
    records = []
    offset = len(DELTA_MAGIC)
    while offset < len(raw):
        start = offset
        if offset + 11 > len(raw):
            raise ValueError("truncated mycelium delta journal")
        op = raw[offset]
        key_length, payload_length, dim = struct.unpack_from("<HII", raw, offset + 1)
        body_end = offset + 11 + key_length + payload_length + dim * 4
        if body_end + 4 > len(raw):
            raise ValueError("truncated mycelium delta journal")
        records.append(
            {
                "op": op,
                "start": start,
                "body_end": body_end,
                "crc": (body_end, body_end + 4),
                "end": body_end + 4,
            }
        )
        offset = body_end + 4
    return records


def flip(raw: bytes, index: int, mask: int = 0xFF) -> bytes:
    if not 0 <= index < len(raw):
        raise IndexError(f"byte offset {index} outside {len(raw)}-byte buffer")
    data = bytearray(raw)
    data[index] ^= mask
    return bytes(data)


def as_mycs2(raw: bytes) -> bytes:
    """Downgrade ``MYCS3`` to the checksum-free ``MYCS2`` variant."""
    split = split_snapshot(raw)
    body = (
        SNAPSHOT_MAGIC_V2
        + struct.pack("<I", len(split["manifest_zlib"]))
        + split["manifest_zlib"]
        + struct.pack("<I", len(split["codes"]))
        + split["codes"]
    )
    return body


def snapshot_mutations(raw: bytes) -> dict[str, bytes]:
    """One-byte mutations of every ``MYCS3`` region plus truncation."""
    split = split_snapshot(raw)
    offsets = split["offsets"]
    manifest_start = offsets["manifest"][0]
    codes_start = offsets["codes"][0]
    mutations = {
        "header_magic": flip(raw, 0),
        "header_length": flip(raw, offsets["manifest_length"][0], 0x01),
        "manifest_byte": flip(raw, manifest_start + len(split["manifest_zlib"]) // 2),
        "packed_code": flip(raw, codes_start + len(split["codes"]) // 2),
        "checksum": flip(raw, len(raw) - 1),
        "truncated": raw[:-8],
    }
    checksum_free = as_mycs2(raw)
    free_manifest_start = len(SNAPSHOT_MAGIC_V2) + 4
    free_manifest_length = struct.unpack_from("<I", checksum_free, len(SNAPSHOT_MAGIC_V2))[0]
    free_codes_start = free_manifest_start + free_manifest_length + 4
    mutations["manifest_byte_nochecksum"] = flip(
        checksum_free, free_manifest_start + free_manifest_length // 2
    )
    mutations["packed_code_nochecksum"] = flip(
        checksum_free, free_codes_start + len(split["codes"]) // 2
    )
    return mutations


def delta_mutations(raw: bytes) -> dict[str, bytes]:
    """One-byte mutations of a ``MYCD3`` frame body, CRC, magic, and tail."""
    records = delta_layout(raw)
    if not records:
        raise ValueError("delta journal has no records to mutate")
    first = records[0]
    return {
        "delta_magic": flip(raw, 0),
        "delta_frame": flip(raw, first["start"] + 11),
        "delta_crc": flip(raw, first["crc"][0]),
        "delta_truncated": raw[:-3],
    }


def golden_dir(root: Path | None = None) -> Path:
    base = root or Path(__file__).resolve().parent
    return base / "golden"
