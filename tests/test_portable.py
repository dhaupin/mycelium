"""Tests for the portable snapshot export."""

import hashlib
import json
import struct
import zlib

import numpy as np
import pytest

from mycelium.portable import (
    MAGIC,
    MAGIC_V1,
    MAGIC_V2,
    export_snapshot,
    read_manifest,
)
from mycelium.store import MyceliumKV


def _store(tmp_path):
    rng = np.random.default_rng(21)
    data = rng.normal(size=(20, 16))
    store = MyceliumKV(
        16,
        compact=True,
        path=tmp_path / "s.npz",
        auto_flush=False,
        fsync=False,
    )
    store.put_many([f"k{i}" for i in range(20)], data)
    store.save()
    return tmp_path / "s.npz"


def _codes_offset(raw, magic):
    offset = len(magic)
    manifest_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    offset += 4
    manifest_bytes = raw[offset : offset + manifest_len]
    offset += manifest_len
    codes_len = struct.unpack("<I", raw[offset : offset + 4])[0]
    return offset + 4, codes_len, manifest_bytes


def test_sorted_reproducible_export_is_byte_identical(tmp_path):
    rng = np.random.default_rng(52)
    keys = [f"k{index:03d}" for index in range(24)]
    vectors = {key: rng.normal(size=16) for key in keys}
    payloads = {key: {"i": index} for index, key in enumerate(keys)}

    def build(name, order):
        store = MyceliumKV(
            16,
            compact=True,
            path=tmp_path / f"{name}.npz",
            auto_flush=False,
            fsync=False,
        )
        store.put_many(
            order,
            [vectors[key] for key in order],
            [payloads[key] for key in order],
        )
        store.flush()
        return store

    first = build("first", keys)
    second = build("second", list(reversed(keys)))
    first_out = tmp_path / "first.mycs"
    second_out = tmp_path / "second.mycs"
    export_snapshot(first.path, first_out, sort_keys=True, timestamps=False)
    export_snapshot(second.path, second_out, sort_keys=True, timestamps=False)

    assert first_out.read_bytes() == second_out.read_bytes()
    manifest = read_manifest(first_out)
    assert "created" not in manifest
    assert manifest["keys"] == keys
    assert [item["i"] for item in manifest["payloads"]] == list(range(len(keys)))


def test_export_portable_snapshot(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s.mycs"
    stats = export_snapshot(snapshot, output)
    manifest = read_manifest(output)

    raw = output.read_bytes()
    assert raw.startswith(MAGIC)
    assert stats["format"] == "MYCS3"
    assert stats["checksum"] is True
    assert stats["durable"] is True
    assert json.loads(zlib.decompress(_codes_offset(raw, MAGIC)[2]))["count"] == 20
    assert manifest["count"] == 20
    assert manifest["dim"] == 16
    assert len(manifest["base_center"]) == 16
    assert len(manifest["base_scale"]) == 2
    assert len(manifest["keys"]) == 20
    assert stats["compressed"] is True
    assert stats["manifest_mb"] < stats["manifest_raw_mb"]
    codes_offset, codes_len, _ = _codes_offset(raw, MAGIC)
    assert codes_len == 20 * manifest["code_nbytes"]
    assert len(raw) == codes_offset + codes_len + 32
    digest = hashlib.sha256(raw[len(MAGIC) : codes_offset + codes_len]).digest()
    assert raw[codes_offset + codes_len :] == digest


def test_export_uncompressed_variant(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s-v1.mycs"
    stats = export_snapshot(snapshot, output, compress=False)

    raw = output.read_bytes()
    assert raw.startswith(MAGIC_V1)
    assert stats["format"] == "MYCS1"
    assert stats["compressed"] is False
    assert stats["checksum"] is False
    manifest = read_manifest(output)
    assert manifest["count"] == 20
    codes_offset, codes_len, _ = _codes_offset(raw, MAGIC_V1)
    assert codes_len == 20 * manifest["code_nbytes"]
    assert len(raw) == codes_offset + codes_len


def test_legacy_mycs2_still_reads(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s-v2.mycs"
    stats = export_snapshot(snapshot, output, checksum=False)

    raw = output.read_bytes()
    assert raw.startswith(MAGIC_V2)
    assert stats["format"] == "MYCS2"
    assert stats["checksum"] is False
    manifest = read_manifest(output)
    codes_offset, codes_len, _ = _codes_offset(raw, MAGIC_V2)
    assert len(raw) == codes_offset + codes_len


def test_inflate_rejects_a_manifest_over_the_cap(monkeypatch):
    from mycelium import portable

    monkeypatch.setattr(portable, "MAX_MANIFEST_BYTES", 32)
    assert portable._inflate(zlib.compress(b"x" * 32)) == b"x" * 32
    with pytest.raises(ValueError, match="too large"):
        portable._inflate(zlib.compress(b"x" * 33))


def test_checksum_rejects_truncated_and_bitflip(tmp_path):
    snapshot = _store(tmp_path)
    output = tmp_path / "s.mycs"
    export_snapshot(snapshot, output)
    raw = output.read_bytes()

    truncated = tmp_path / "truncated.mycs"
    truncated.write_bytes(raw[:-1])
    with pytest.raises(ValueError, match="truncated|checksum"):
        read_manifest(truncated)

    codes_offset, _, _ = _codes_offset(raw, MAGIC)
    corrupted = bytearray(raw)
    corrupted[codes_offset + 5] ^= 0xFF
    bitflip = tmp_path / "bitflip.mycs"
    bitflip.write_bytes(bytes(corrupted))
    with pytest.raises(ValueError, match="checksum"):
        read_manifest(bitflip)
