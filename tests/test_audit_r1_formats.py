"""Audit round 1: persistence-format, colony, and forager edge regressions."""

from __future__ import annotations

import binascii
import copy
import hashlib
import json
import os
import struct
import zlib
from pathlib import Path

import pytest

from mycelium import portable4
from mycelium.colony import (
    ColonyError,
    add_claims,
    empty_colony,
    load_receipts,
    merge,
)
from mycelium.forage import (
    _metrics,
    _spec,
    digest,
    receipt_body,
    run_foray,
    select_claims,
    shard_id,
    verify_foray,
)
from mycelium.lane_lab import build_profile, evaluate_lane
from mycelium.portable import MAGIC, read_manifest, read_snapshot
from mycelium.portable_reader import load_portable
from mycelium.pools import load_pools
from mycelium.store import delta as delta_mod
from mycelium.store import wal
from mycelium.store.sharding import ShardedDB
from mycelium.store.succession import Generation, export_portable


@pytest.fixture(scope="module")
def forage_run(tmp_path_factory):
    profile = build_profile("fixed-64")
    foray = {
        "schema": "mycelium-foray@1",
        "foray": "audit-r1",
        "corpus": {"profile": "fixed-64", "hash": profile["hash"]},
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6],
            "residual_bits": [5],
            "block": [0],
            "fit": ["per-block-center-scale"],
            "search": ["flat"],
        },
    }
    root = tmp_path_factory.mktemp("forage")
    manifest = root / "foray.json"
    manifest.write_text(json.dumps(foray), encoding="utf-8")
    out = root / "out"
    run_foray(manifest, out, max_units=1)
    receipt_path = next((out / "receipts").glob("*.json"))
    return {
        "foray": foray,
        "profile": profile,
        "out": out,
        "receipt": json.loads(receipt_path.read_text(encoding="utf-8")),
    }


def _receipt_dir(tmp_path, run, receipt_text=None) -> Path:
    out = tmp_path / "out"
    receipts = out / "receipts"
    receipts.mkdir(parents=True)
    (out / "foray.json").write_text(json.dumps(run["foray"]), encoding="utf-8")
    target = receipts / f"{run['receipt']['shard']}.json"
    if receipt_text is None:
        target.write_text(json.dumps(run["receipt"]), encoding="utf-8")
    else:
        target.write_text(receipt_text, encoding="utf-8")
    return out


def _signed_receipt(run, **changes):
    receipt = copy.deepcopy(run["receipt"])
    receipt.update(changes)
    receipt["receipt_hash"] = digest(receipt_body(receipt))
    return receipt


def test_verify_reports_malformed_receipt_files_without_crashing(tmp_path, forage_run):
    receipt = forage_run["receipt"]
    deep = json.dumps(receipt)[:-1] + ',"extra":' + "[" * 20000 + "]" * 20000 + "}"
    nan = json.dumps(receipt).replace('"wall_ms": ', '"wall_ms": NaN, "x": ', 1)
    for number, text in enumerate(("[]", "not json", deep, nan)):
        out = _receipt_dir(tmp_path / str(number), forage_run, text)
        report = verify_foray(out)
        assert report["valid"] is False
        assert report["checked"] == 1
        assert report["errors"]


def test_verify_rejects_a_receipt_for_a_unit_outside_the_foray_grid(
    tmp_path, forage_run
):
    foray = forage_run["foray"]
    profile = forage_run["profile"]
    receipt = forage_run["receipt"]

    unlisted = dict(receipt["unit"])
    unlisted["base_bits"] = 4
    spec = _spec(unlisted)
    forged = _signed_receipt(
        forage_run,
        unit=unlisted,
        spec=spec.to_dict(),
        shard=shard_id(unlisted, foray),
        metrics=_metrics(evaluate_lane(spec, profile)),
    )
    out = _receipt_dir(tmp_path / "unlisted", forage_run, json.dumps(forged))
    report = verify_foray(out)
    assert report["valid"] is False
    assert any("foray grid" in error for error in report["errors"])

    extra = dict(receipt["unit"])
    extra["note"] = "extra"
    forged = _signed_receipt(
        forage_run,
        unit=extra,
        spec=_spec(extra).to_dict(),
        shard=shard_id(extra, foray),
    )
    out = _receipt_dir(tmp_path / "extra", forage_run, json.dumps(forged))
    report = verify_foray(out)
    assert report["valid"] is False
    assert any("foray grid" in error for error in report["errors"])


def test_colony_merge_rekeys_receipts_and_claims(tmp_path, forage_run):
    first = _signed_receipt(forage_run, device="one")
    second = _signed_receipt(forage_run, device="two")
    left = {**empty_colony(), "receipts": {"wrong-key": first}}
    right = {**empty_colony(), "receipts": {"wrong-key": second}}
    merged = merge(left, right)
    assert set(merged["receipts"]) == {
        first["receipt_hash"],
        second["receipt_hash"],
    }
    reversed_merge = merge(right, left)
    assert reversed_merge["receipts"] == merged["receipts"]

    claim = {
        "shard": "s1",
        "device": "d",
        "expires": "2027-01-01T00:00:00+00:00",
    }
    merged = merge(
        empty_colony(), {**empty_colony(), "claims": {"mis-keyed": claim}}
    )
    assert merged["claims"] == {"s1": claim}


def test_colony_rejects_poisoned_records_with_colony_error():
    bad_states = [
        {"claims": {"s": ["not-an-object"]}},
        {"claims": {"s": {"device": "d", "expires": "x"}}},
        {"forays": {"f": "not-an-object"}},
        {"forays": {"f": {"version": "x"}}},
        {"receipts": {"r": "not-an-object"}},
        {"devices": [1, 2]},
    ]
    for section in bad_states:
        state = {**empty_colony(), **section}
        with pytest.raises(ColonyError):
            merge(empty_colony(), state)
    with pytest.raises(ColonyError):
        add_claims(empty_colony(), [["not-an-object"]])


def test_colony_load_receipts_wraps_malformed_json(tmp_path):
    for number, text in enumerate(
        ("[]", '{"x": NaN}', '{"x":' + "[" * 20000 + "]" * 20000 + "}")
    ):
        folder = tmp_path / str(number)
        folder.mkdir()
        (folder / "bad.json").write_text(text, encoding="utf-8")
        with pytest.raises(ColonyError):
            load_receipts(folder)


def test_select_claims_treats_a_malformed_claim_as_free(forage_run):
    foray = forage_run["foray"]
    sid = shard_id(next(iter(_units(foray))), foray)
    state = {**empty_colony(), "claims": {sid: ["poison"]}}
    claims = select_claims(foray, state, "device", count=1, now="2026-01-01T00:00:00+00:00")
    assert [claim["shard"] for claim in claims] == [sid]


def _units(foray):
    from mycelium.forage import expand_units

    return expand_units(foray)


def _wal_frame(body: bytes) -> bytes:
    return (
        wal.MAGIC
        + struct.pack("<II", len(body), zlib.crc32(body) & 0xFFFFFFFF)
        + body
    )


def _delete_body(key: bytes) -> bytes:
    return b"\x03" + struct.pack("<H", len(key)) + key


def test_wal_rejects_trailing_bytes_in_a_frame_body(tmp_path):
    good = _delete_body(b"k")
    assert wal.decode_record(good) == {"op": "delete", "key": "k"}
    with pytest.raises(ValueError, match="trailing"):
        wal.decode_record(good + b"JUNK")

    path = tmp_path / "trailing.wal"
    path.write_bytes(_wal_frame(good + b"JUNK"))
    report = {}
    assert list(wal.read_records(path, repair=True, report=report)) == []
    assert report["truncated_bytes"] > 0
    assert path.read_bytes() == wal.MAGIC


def test_wal_legacy_jsonl_non_object_line_is_a_corrupt_tail(tmp_path):
    path = tmp_path / "legacy.wal"
    path.write_text(
        '{"op":"delete","key":"a"}\n[1,2]\n{"op":"delete","key":"b"}\n',
        encoding="utf-8",
    )
    report = {}
    assert list(wal.read_records(path, repair=False, report=report)) == [
        {"op": "delete", "key": "a"}
    ]
    assert report["deferred"] is True

    report = {}
    records = list(wal.read_records(path, repair=True, report=report))
    assert records == [{"op": "delete", "key": "a"}]
    assert report["truncated_bytes"] > 0
    assert path.read_text(encoding="utf-8") == '{"op":"delete","key":"a"}\n'


def test_wal_deep_json_payload_is_a_damaged_tail_not_a_crash(tmp_path):
    deep = b"[" * 20000 + b"]" * 20000
    body = (
        b"\x01"
        + struct.pack("<H", 1)
        + b"k"
        + struct.pack("<I", len(deep))
        + deep
        + struct.pack("<H", 1)
        + struct.pack("<f", 0.0)
    )
    with pytest.raises(ValueError, match="nested too deeply"):
        wal.decode_record(body)
    path = tmp_path / "deep.wal"
    path.write_bytes(_wal_frame(body))
    report = {}
    assert list(wal.read_records(path, repair=False, report=report)) == []
    assert report["deferred"] is True


def _deep_mycs3(deep_json: str) -> bytes:
    manifest = zlib.compress(deep_json.encode("utf-8"))
    body = MAGIC + struct.pack("<I", len(manifest)) + manifest + struct.pack("<I", 0)
    return body + hashlib.sha256(body[len(MAGIC) :]).digest()


def test_portable_deep_manifest_json_raises_value_error(tmp_path):
    path = tmp_path / "deep.mycs3"
    path.write_bytes(
        _deep_mycs3(
            '{"dim":8,"count":0,"keys":[],"payloads":[],"x":'
            + "[" * 20000
            + "]" * 20000
            + "}"
        )
    )
    for reader in (read_snapshot, read_manifest, load_portable):
        with pytest.raises(ValueError, match="nested too deeply"):
            reader(path)


def _raw_mycs4_with_payload(payload: bytes) -> bytes:
    manifest = {"version": 4, "dim": 4, "count": 1, "code_nbytes": 1}
    manifest["content_hash"] = portable4.content_hash(manifest)
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    record_index = struct.pack("<QQ", 0, 0) + struct.pack("<QQ", 1, len(payload))
    sections = [
        (portable4.SECTION_MANIFEST, manifest_bytes),
        (portable4.SECTION_RECORD_INDEX, record_index),
        (portable4.SECTION_KEY_BLOB, b"k"),
        (portable4.SECTION_PAYLOAD_BLOB, payload),
        (portable4.SECTION_CODES, b"\x00"),
    ]
    directory_length = len(sections) * portable4.ENTRY_SIZE
    cursor = portable4.HEADER_SIZE + directory_length
    entries = []
    chunks = []
    for section_id, data in sections:
        padding = (-cursor) % 8
        if padding:
            chunks.append(b"\x00" * padding)
            cursor += padding
        entries.append((section_id, cursor, len(data), zlib.crc32(data) & 0xFFFFFFFF))
        chunks.append(data)
        cursor += len(data)
    file_length = cursor
    directory = b"".join(
        struct.pack("<IIQQII", section_id, 0, offset, length, crc, 0)
        for section_id, offset, length, crc in entries
    )
    prefix = (
        portable4.MAGIC
        + struct.pack("<HHH", 1, 0, portable4.HEADER_SIZE)
        + struct.pack("<I", len(sections))
        + struct.pack("<QQ", file_length, portable4.HEADER_SIZE)
        + struct.pack("<I", directory_length)
    )
    header = (
        prefix
        + struct.pack("<I", zlib.crc32(prefix) & 0xFFFFFFFF)
        + b"\x00" * 24
    )
    return header + directory + b"".join(chunks)


def test_mycs4_deep_payload_json_raises_value_error():
    raw = _raw_mycs4_with_payload(b"[" * 20000 + b"]" * 20000)
    for reader in (portable4.inspect_snapshot, portable4.parse_snapshot):
        with pytest.raises(ValueError, match="nested too deeply"):
            reader(raw)
    with pytest.raises(ValueError, match="nested too deeply"):
        portable4.read_record(raw, 0)


def _sharded_portable(tmp_path, name="portable"):
    root = tmp_path / f"{name}-source"
    db = ShardedDB(root, dim=4, shards=2, compact=True, auto_flush=False)
    db.put("a", [0.0, 0.0, 0.0, 1.0], {})
    db.put_many(["b", "c"], [[0.0, 0.0, 0.0, 1.0], [0.0, 1.0, 0.0, 0.0]], [{}, {}])
    db.flush()
    db.close()
    output = tmp_path / name
    manifest = export_portable(root, Generation("g", compact=True, shards=2), output, 4)
    return output, manifest


def test_sharded_portable_roundtrip_records_actual_shard_codec(tmp_path):
    output, manifest = _sharded_portable(tmp_path)
    assert manifest["lane"]["codec"] == "packed-d4"
    assert [entry["codec"] for entry in manifest["shards"]] == ["packed-d4", "packed-d4"]
    loaded = ShardedDB.load_portable(output)
    assert loaded.dim == 4
    assert len(loaded) == 3
    assert loaded.shards[0].compact_codec == "packed-d4"


def test_sharded_load_portable_rejects_bad_manifest_types_and_symlink(tmp_path):
    output, _manifest = _sharded_portable(tmp_path)
    manifest_path = output / "manifest.json"
    original = json.loads(manifest_path.read_text(encoding="utf-8"))

    mutations = [
        lambda m: m.update(version=None),
        lambda m: m["shards"][0].update(id=None),
        lambda m: m["shards"][0].update(count=[]),
        lambda m: m["shards"][0].update(code_nbytes="x"),
        lambda m: m["shards"][0].update(codec=5),
        lambda m: m["shards"][0].update(sha256=None),
    ]
    for number, mutate in enumerate(mutations):
        manifest = copy.deepcopy(original)
        mutate(manifest)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError):
            ShardedDB.load_portable(output)

    manifest_path.write_text(json.dumps(original), encoding="utf-8")
    real = tmp_path / "real-manifest.json"
    real.write_text(json.dumps(original), encoding="utf-8")
    manifest_path.unlink()
    os.symlink(real, manifest_path)
    with pytest.raises(ValueError, match="symlinked portable shard manifest"):
        ShardedDB.load_portable(output)


def test_native_shard_manifest_non_numeric_storage_bits_is_value_error(tmp_path):
    root = tmp_path / "native"
    db = ShardedDB(root, dim=4, shards=2, compact=True, auto_flush=False)
    db.put("a", [0.0, 0.0, 0.0, 1.0], {})
    db.flush()
    db.close()
    manifest_path = root / "manifest.json"
    original = json.loads(manifest_path.read_text(encoding="utf-8"))
    for value in (None, "x"):
        manifest = copy.deepcopy(original)
        manifest["storage"]["compact_bits"] = value
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="base bits"):
            ShardedDB(root, dim=4, shards=2, readonly=True)


def test_delta_deep_payload_json_raises_value_error(tmp_path):
    deep = b"[" * 20000 + b"]" * 20000
    body = (
        struct.pack("<BHII", 1, 1, len(deep), 0)
        + b"k"
        + deep
    )
    record = body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)
    path = tmp_path / "deep.delta"
    path.write_bytes(delta_mod.MAGIC + record)
    with pytest.raises(ValueError, match="nested too deeply"):
        delta_mod.read_delta(path)


def test_pool_catalog_rejects_a_trailing_newline_in_a_pool_id(tmp_path):
    catalog = tmp_path / "pools.json"
    catalog.write_text(
        json.dumps(
            {
                "schema": "mycelium-pools@1",
                "pools": [
                    {
                        "id": "ok\n",
                        "title": "t",
                        "description": "d",
                        "foray": {},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="invalid pool id"):
        load_pools(catalog)
