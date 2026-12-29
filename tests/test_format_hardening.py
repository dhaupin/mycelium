"""Negative corpus and deterministic fuzzing for the portable formats.

Readers must fail closed with ``ValueError`` for malformed bytes. A crash with
``struct.error``, ``zlib.error``, ``UnicodeDecodeError``, or ``IndexError`` is a
reader bug, not an input contract.
"""

from __future__ import annotations

import binascii
import hashlib
import json
import random
import struct
import zlib

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium import portable4
from mycelium.portable import MAGIC, read_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store.kv import MyceliumKV
from mycelium.store.delta import (
    MAGIC as DELTA_MAGIC,
    DeltaRecord,
    append_delta,
    read_delta,
)
from mycelium.store.wal import append_records


@pytest.fixture()
def artifacts(tmp_path):
    db_path = tmp_path / "db.myc"
    db = MyceliumDB.open(db_path, dim=8, compact=True, auto_flush=False)
    rng = np.random.default_rng(20261212)
    for index in range(8):
        db.put(f"k{index}", rng.normal(size=8), {"index": index})
    db.close()
    mycs3 = tmp_path / "base.mycs3"
    mycs4 = tmp_path / "base.mycs4"
    with MyceliumDB.open(db_path, readonly=True) as reader:
        reader.export_portable(mycs3)
        reader.export_portable(mycs4, format="mycs4")
    journal = tmp_path / "journal.mycd3"
    append_delta(
        journal,
        [
            DeltaRecord(
                op=1,
                key="delta",
                vector=np.zeros(8),
                payload={"ok": True},
            )
        ],
    )
    return {
        "mycs3": mycs3.read_bytes(),
        "mycs4": mycs4.read_bytes(),
        "mycd3": journal.read_bytes(),
    }


def test_append_delta_rejects_a_key_over_the_u16_limit(tmp_path):
    journal = tmp_path / "long.mycd3"
    with pytest.raises(ValueError, match="too long"):
        append_delta(
            journal,
            [DeltaRecord(op=1, key="k" * 65536, vector=np.zeros(1), payload={})],
        )
    assert not journal.exists()


def test_append_delta_rejects_non_finite_payloads(tmp_path):
    journal = tmp_path / "nan.mycd3"
    with pytest.raises(ValueError, match="JSON compliant"):
        append_delta(
            journal,
            [
                DeltaRecord(
                    op=1,
                    key="k",
                    vector=np.zeros(1),
                    payload={"value": float("nan")},
                )
            ],
        )
    assert not journal.exists()


def test_delta_preserves_a_scalar_payload(tmp_path):
    journal = tmp_path / "scalar.mycd3"
    append_delta(
        journal,
        [DeltaRecord(op=1, key="k", vector=np.zeros(1), payload=0)],
    )
    assert read_delta(journal).records[0].payload == 0


def test_append_wal_rejects_non_finite_vectors(tmp_path):
    journal = tmp_path / "nan.wal"
    with pytest.raises(ValueError, match="non-finite"):
        append_records(
            journal,
            [{"op": "put", "key": "k", "vector": [float("nan")], "payload": {}}],
        )
    assert not journal.exists()


def test_snapshot_rejects_index_kwargs_that_override_store_options(tmp_path):
    path = tmp_path / "index-kwargs.npz"
    store = MyceliumKV(8, index="e8pq", compact=True, auto_flush=False)
    store.put("k", [0.0] * 8, {"ok": True})
    store.flush(path)
    with np.load(path, allow_pickle=False) as data:
        arrays = {name: data[name] for name in data.files}
    meta = json.loads(str(arrays["meta"]))
    meta["index_kwargs"] = {"path": str(tmp_path / "escape.npz")}
    arrays["meta"] = np.array(json.dumps(meta))
    np.savez_compressed(path, **arrays)
    with pytest.raises(ValueError, match="unsupported index kwargs"):
        MyceliumKV.load(path)


def test_read_delta_rejects_non_finite_payloads(tmp_path):
    journal = tmp_path / "nan-read.mycd3"
    journal.write_bytes(
        DELTA_MAGIC
        + _delta_record(payload=b'{"value":NaN}', vector=b"\x00" * 4)
    )
    with pytest.raises(ValueError, match="non-finite"):
        read_delta(journal)


def _write(tmp_path, name, raw):
    path = tmp_path / name
    path.write_bytes(bytes(raw))
    return path


def _wrap_mycs3(manifest_bytes, codes):
    manifest_bytes = zlib.compress(manifest_bytes)
    body = (
        MAGIC
        + struct.pack("<I", len(manifest_bytes))
        + manifest_bytes
        + struct.pack("<I", len(codes))
        + codes
    )
    return body + hashlib.sha256(body[len(MAGIC) :]).digest()


def _build_mycs3(manifest, codes):
    return _wrap_mycs3(
        json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8"),
        codes,
    )


def _delta_record(op=1, key=b"k", payload=b"{}", vector=b"\x00" * 32):
    header = struct.pack("<BHII", op, len(key), len(payload), len(vector) // 4)
    body = header + key + payload + vector
    return body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)


def _mycs4_with(artifacts, mutate):
    manifest, codes = portable4.parse_snapshot(artifacts["mycs4"])
    keys = manifest["keys"]
    payloads = manifest["payloads"]
    code_nbytes = int(manifest["code_nbytes"])
    manifest = dict(manifest)
    manifest.pop("keys")
    manifest.pop("payloads")
    manifest.pop("content_hash")
    mutate(manifest)
    return portable4.build_snapshot(
        manifest,
        keys,
        payloads,
        [
            codes[index * code_nbytes : (index + 1) * code_nbytes]
            for index in range(len(keys))
        ],
    )


def test_mycs3_negative_corpus(artifacts, tmp_path):
    raw = artifacts["mycs3"]
    manifest, codes, _ = read_snapshot(_write(tmp_path, "ok.mycs3", raw))

    cases = {
        "bad-magic": b"XXXX\n" + raw[6:],
        "truncated": raw[:20],
        "bad-checksum": raw[:-1] + bytes([raw[-1] ^ 0x01]),
        "trailing": raw + b"\x00",
        "not-json": _wrap_mycs3(b"{not json", codes),
        "non-finite": _wrap_mycs3(
            b'{"dim":8,"count":0,"keys":[],"payloads":[],"NaN":NaN}', b""
        ),
        "not-object": _build_mycs3([], codes),
        "unknown-codec": _build_mycs3({**manifest, "codec": "nope"}, codes),
        "zero-dim": _build_mycs3({**manifest, "dim": 0}, codes),
        "negative-count": _build_mycs3({**manifest, "count": -1}, codes),
        "short-keys": _build_mycs3({**manifest, "keys": manifest["keys"][:-1]}, codes),
        "duplicate-keys": _build_mycs3(
            {**manifest, "keys": [manifest["keys"][0]] * len(manifest["keys"])},
            codes,
        ),
        "bad-payloads": _build_mycs3({**manifest, "payloads": "bad"}, codes),
        "short-codes": _build_mycs3(manifest, codes[:-1]),
    }
    for name, data in cases.items():
        path = _write(tmp_path, f"{name}.mycs3", data)
        with pytest.raises(ValueError):
            load_portable(path)


def test_mycs3_corrupt_compressed_manifest_is_value_error(artifacts, tmp_path):
    manifest, codes, _ = read_snapshot(
        _write(tmp_path, "ok.mycs3", artifacts["mycs3"])
    )
    good = zlib.compress(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    rnd = random.Random(77)
    for index in range(40):
        data = bytearray(good)
        position = rnd.randrange(len(data))
        data[position] ^= 0xFF
        body = (
            MAGIC
            + struct.pack("<I", len(data))
            + bytes(data)
            + struct.pack("<I", len(codes))
            + codes
        )
        raw = body + hashlib.sha256(body[len(MAGIC) :]).digest()
        path = _write(tmp_path, f"zlib-{index}.mycs3", raw)
        try:
            load_portable(path)
        except ValueError:
            pass
        except Exception as error:
            pytest.fail(
                f"corrupt zlib leaked {type(error).__name__}: {error}"
            )


def test_mycs4_negative_corpus(artifacts, tmp_path):
    raw = artifacts["mycs4"]

    def unknown_codec(manifest):
        manifest["codec"] = "nope"

    def zero_dim(manifest):
        manifest["dim"] = 0

    def bad_descriptor_id(manifest):
        manifest["codec_descriptor"]["id"] = "nope"

    def bad_descriptor_digest(manifest):
        manifest["codec_descriptor"]["digest"] = "0" * 64

    def bad_descriptor_version(manifest):
        manifest["codec_descriptor"]["version"] = 2

    def descriptor_dim(manifest):
        manifest["codec_descriptor"]["params"]["dim"] = 9
        manifest["codec_descriptor"]["digest"] = hashlib.sha256(
            portable4.canonical_json(
                manifest["codec_descriptor"]["params"]
            ).encode("utf-8")
        ).hexdigest()

    cases = {
        "bad-magic": b"XXXX4\n" + raw[6:],
        "truncated": raw[:40],
        "bad-header-crc": raw[:36] + bytes([raw[36] ^ 0x01]) + raw[37:],
        "trailing": raw + b"\x00",
        "unknown-codec": _mycs4_with(artifacts, unknown_codec),
        "zero-dim": _mycs4_with(artifacts, zero_dim),
        "bad-descriptor-id": _mycs4_with(artifacts, bad_descriptor_id),
        "bad-descriptor-digest": _mycs4_with(artifacts, bad_descriptor_digest),
        "bad-descriptor-version": _mycs4_with(artifacts, bad_descriptor_version),
        "descriptor-dim": _mycs4_with(artifacts, descriptor_dim),
    }
    for name, data in cases.items():
        path = _write(tmp_path, f"{name}.mycs4", data)
        with pytest.raises(ValueError):
            load_portable(path)


def test_mycs4_rejects_duplicate_keys(artifacts, tmp_path):
    manifest, codes = portable4.parse_snapshot(artifacts["mycs4"])
    keys = list(manifest["keys"])
    keys[1] = keys[0]
    payloads = manifest["payloads"]
    code_nbytes = int(manifest["code_nbytes"])
    manifest = dict(manifest)
    manifest.pop("keys")
    manifest.pop("payloads")
    manifest.pop("content_hash")
    raw = portable4.build_snapshot(
        manifest,
        keys,
        payloads,
        [
            codes[index * code_nbytes : (index + 1) * code_nbytes]
            for index in range(len(keys))
        ],
    )
    path = _write(tmp_path, "duplicate.mycs4", raw)
    with pytest.raises(ValueError, match="unique"):
        load_portable(path)


def test_mycd3_negative_corpus(tmp_path):
    good = _delta_record()
    cases = {
        "bad-magic": b"XXXX3\n" + good,
        "truncated-header": DELTA_MAGIC + good[:5],
        "unknown-op": DELTA_MAGIC + _delta_record(op=9),
        "bad-crc": DELTA_MAGIC + good[:-1] + bytes([good[-1] ^ 0x01]),
        "truncated-key": DELTA_MAGIC
        + struct.pack("<BHII", 1, 10, 0, 0)
        + b"x",
        "truncated-vector": DELTA_MAGIC
        + struct.pack("<BHII", 1, 1, 0, 8)
        + b"k",
        "bad-utf8-key": DELTA_MAGIC + _delta_record(key=b"\xff\xfe"),
        "bad-json-payload": DELTA_MAGIC + _delta_record(payload=b"{not json"),
    }
    for name, data in cases.items():
        path = _write(tmp_path, f"{name}.mycd3", data)
        with pytest.raises(ValueError):
            read_delta(path)


@pytest.mark.parametrize("kind", ["mycs3", "mycs4", "mycd3"])
def test_seeded_mutations_only_raise_value_error(artifacts, tmp_path, kind):
    raw = artifacts[kind]
    reader = read_delta if kind == "mycd3" else load_portable
    rnd = random.Random(20261212)
    for index in range(120):
        data = bytearray(raw)
        for _ in range(rnd.randint(1, 4)):
            position = rnd.randrange(len(data))
            data[position] ^= 1 << rnd.randrange(8)
        path = _write(tmp_path, f"{kind}-{index}.bin", data)
        try:
            reader(path)
        except ValueError:
            pass
        except Exception as error:
            pytest.fail(
                f"{kind} mutation {index} leaked {type(error).__name__}: {error}"
            )


RESIDUAL_CODEC_CASES = [
    ("packed-residual-e8", 5),
    ("packed-residual-e8-hp", 12),
    ("packed-residual-e8-e8", 5),
]


def _fitted_codec(codec_id: str, bits: int):
    from mycelium.store.codec_registry import make_codec

    codec = make_codec(codec_id, 64, 8, bits)
    codec.fit(np.random.default_rng(3301).standard_normal((64, 64)))
    return codec


@pytest.mark.parametrize("codec_id,bits", RESIDUAL_CODEC_CASES)
def test_residual_decode_rejects_non_finite_scale(codec_id, bits):
    codec = _fitted_codec(codec_id, bits)
    code = codec.encode(np.random.default_rng(7).standard_normal(64))
    assert np.all(np.isfinite(codec.decode(code)))
    with pytest.raises(ValueError, match="finite"):
        codec.decode(b"\xff" * len(code))
    with pytest.raises(ValueError, match="finite"):
        codec.decode_batch([code, b"\xff" * len(code)])
    assert codec.decode_batch([code]).shape == (1, 64)


@pytest.mark.parametrize("codec_id,bits", RESIDUAL_CODEC_CASES)
def test_residual_decode_seeded_sweep_never_returns_non_finite(codec_id, bits):
    codec = _fitted_codec(codec_id, bits)
    nbytes = codec.nbytes
    for seed in range(200):
        payload = np.random.default_rng(seed).integers(0, 256, nbytes, dtype=np.uint8)
        try:
            decoded = codec.decode(payload.tobytes())
        except ValueError:
            continue
        assert np.all(np.isfinite(decoded)), f"seed {seed} decoded non-finite"


def test_verify_reports_a_corrupt_compact_code(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "verify.myc",
        dim=64,
        compact=True,
        compact_codec="packed-residual-e8",
        auto_flush=False,
    )
    rng = np.random.default_rng(3)
    for index in range(64):
        db.put(f"k{index}", rng.standard_normal(64))
    db.flush()
    report = db.verify()
    assert report["ok"] is True
    assert report["codes_ok"] is True

    corrupt = bytearray(bytes(db.store._codes[7]))
    corrupt[-4:] = b"\x00\x00\x80\x7f"
    db.store._codes[7] = bytes(corrupt)
    with pytest.raises(ValueError, match="k7"):
        db.verify()
    db.close()
