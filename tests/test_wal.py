"""Tests for the append-only write-ahead log."""

import base64
import json
import struct
import zlib

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.store import MyceliumKV
from mycelium.store.wal import (
    MAGIC,
    MAGIC_V1,
    append_records,
    decode_record,
    encode_record,
    read_records,
)


def _store(tmp_path, **kwargs):
    return MyceliumKV(
        4,
        path=tmp_path / "s.npz",
        auto_flush=False,
        fsync=False,
        **kwargs,
    )


def test_wal_replays_unflushed_mutations(tmp_path):
    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    store.put("keep", [5, 5, 5, 5])
    store.flush()
    assert (tmp_path / "s.npz.wal").stat().st_size == 0

    store.put("b", [2, 2, 2, 2])
    store.delete("a")
    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)

    assert "a" not in loaded
    assert np.allclose(loaded.get("b")[0], [2, 2, 2, 2])
    assert loaded._dirty is True
    assert loaded.nearest([2, 2, 2, 2], k=1)[0].key == "b"


def test_wal_put_many_replays(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()

    store.put_many(
        ["a", "b"], [[1, 1, 1, 1], [2, 2, 2, 2]], [{"i": 1}, {"i": 2}]
    )
    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)

    assert set(loaded.keys()) == {"seed", "a", "b"}
    assert loaded.get("a")[1] == {"i": 1}


def test_wal_batch_encoder_accepts_raw_codes_and_arrays():
    record = {
        "op": "put_many_code",
        "items": [
            {
                "key": "a",
                "code": b"\x00\x01\x02",
                "payload": None,
            }
        ],
    }
    decoded = decode_record(encode_record(record)[8:])
    assert decoded["items"][0]["code"] == base64.b64encode(b"\x00\x01\x02").decode(
        "ascii"
    )
    assert decoded["items"][0]["payload"] is None

    vector = np.asarray([1.5, -2.0, 0.0, 3.25], dtype=np.float64)
    decoded = decode_record(
        encode_record(
            {
                "op": "put_many",
                "items": [{"key": "b", "vector": vector, "payload": None}],
            }
        )[8:]
    )
    assert np.array_equal(decoded["items"][0]["vector"], vector.astype(np.float32))


def test_legacy_json_wal_accepts_raw_batch_values(tmp_path):
    wal = tmp_path / "legacy.wal"
    wal.write_text('{"op":"delete","key":"seed"}\n', encoding="utf-8")
    append_records(
        wal,
        [
            {
                "op": "put_many_code",
                "items": [
                    {
                        "key": "a",
                        "code": b"\x00\x01\x02",
                        "payload": {"i": 1},
                    }
                ],
            }
        ],
        fsync=False,
    )

    records = list(read_records(wal))
    assert records[0] == {"op": "delete", "key": "seed"}
    assert records[1]["items"][0]["code"] == "AAEC"
    assert records[1]["items"][0]["payload"] == {"i": 1}


def test_wal_truncated_tail_is_ignored(tmp_path):
    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    store.flush()
    store.put("b", [2, 2, 2, 2])
    from mycelium.store.wal import encode_record

    frame = encode_record(
        {"op": "put", "key": "c", "vector": np.zeros(4), "payload": None}
    )
    with open(tmp_path / "s.npz.wal", "ab") as handle:
        handle.write(frame[: len(frame) // 2])

    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert "b" in loaded
    assert "c" not in loaded


def test_torn_tail_is_repaired_before_later_appends(tmp_path):
    """A crash mid-append must not corrupt replay or swallow the next acked write.

    Left in place, the partial frame is completed by the next append's bytes,
    which can decode as a garbage record, and the reader then stops mid-frame so
    every later write is lost on the next crash.
    """
    from mycelium.store.wal import encode_record

    store = _store(tmp_path)
    store.put("before", [1, 1, 1, 1])
    store.flush()
    store.put("replayed", [2, 2, 2, 2])
    frame = encode_record(
        {"op": "put", "key": "torn", "vector": np.zeros(4), "payload": None}
    )
    with open(tmp_path / "s.npz.wal", "ab") as handle:
        handle.write(frame[: len(frame) // 2])

    recovered = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert recovered.keys() == ["before", "replayed"]
    recovered.put("after", [7, 7, 7, 7])

    again = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert "after" in again
    assert "torn" not in again
    assert np.allclose(again.get("after")[0], [7, 7, 7, 7])


def test_torn_legacy_line_is_repaired_before_later_appends(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    (tmp_path / "s.npz.wal").write_bytes(
        b'{"op":"put","key":"legacy","vector":[3,3,3,3],"payload":null}\n'
        b'{"op":"put","key":"half","vector":[2,2'
    )

    recovered = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert recovered.keys() == ["seed", "legacy"]
    recovered.put("after", [4, 4, 4, 4])

    again = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert "after" in again
    assert "half" not in again


def test_readonly_open_does_not_repair_torn_wal(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    store.put("replayed", [2, 2, 2, 2])
    from mycelium.store.wal import encode_record

    frame = encode_record(
        {"op": "put", "key": "torn", "vector": np.zeros(4), "payload": None}
    )
    wal = tmp_path / "s.npz.wal"
    with open(wal, "ab") as handle:
        handle.write(frame[: len(frame) // 2])
    before = wal.read_bytes()

    with MyceliumDB.open(tmp_path / "s.npz", readonly=True) as db:
        assert db.keys() == ["seed", "replayed"]
    assert wal.read_bytes() == before


def test_flush_compacts_wal(tmp_path):
    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    store.put("b", [2, 2, 2, 2])
    assert (tmp_path / "s.npz.wal").stat().st_size > 0

    store.flush()
    assert (tmp_path / "s.npz.wal").stat().st_size == 0
    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert set(loaded.keys()) == {"a", "b"}


def test_log_disabled_writes_no_wal(tmp_path):
    store = MyceliumKV(
        4,
        path=tmp_path / "s.npz",
        auto_flush=False,
        fsync=False,
        log=False,
    )
    store.put("a", [1, 1, 1, 1])
    store.flush()
    assert not (tmp_path / "s.npz.wal").exists()

    store.put("b", [2, 2, 2, 2])
    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False, log=False)
    assert "b" not in loaded


def test_wal_replay_invalidates_warm_index(tmp_path):
    store = MyceliumKV(
        16,
        path=tmp_path / "s.npz",
        auto_flush=False,
        fsync=False,
        index="e8ivf",
        nlist=4,
        nprobe=2,
        candidates=50,
    )
    data = np.eye(16)[:8]
    store.put_many([f"k{i}" for i in range(8)], data)
    store.build_index()
    store.flush()
    store.put("new", np.ones(16))

    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert loaded._dirty is True
    assert loaded.nearest(np.ones(16), k=1)[0].key == "new"


def test_binary_wal_starts_with_magic_and_crc(tmp_path):
    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    raw = (tmp_path / "s.npz.wal").read_bytes()
    assert raw.startswith(MAGIC)
    length, checksum = struct.unpack("<II", raw[len(MAGIC) : len(MAGIC) + 8])
    body = raw[len(MAGIC) + 8 : len(MAGIC) + 8 + length]
    assert len(body) == length
    assert zlib.crc32(body) & 0xFFFFFFFF == checksum


def test_mutated_wal_body_is_rejected_and_repaired(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    store.put("bad", [1, 1, 1, 1])
    store.put("good", [2, 2, 2, 2])
    wal = tmp_path / "s.npz.wal"
    raw = bytearray(wal.read_bytes())
    length, _ = struct.unpack("<II", raw[len(MAGIC) : len(MAGIC) + 8])
    raw[len(MAGIC) + 8 + length - 1] ^= 0x01
    wal.write_bytes(raw)
    before = len(raw)

    loaded = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)

    assert loaded.keys() == ["seed"]
    assert loaded.wal_repair == {
        "truncated_bytes": before - len(MAGIC),
        "dropped_frames": 1,
        "keys": ["good"],
        "reason": "checksum",
    }
    loaded.put("after", [9, 9, 9, 9])
    again = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert again.keys() == ["seed", "after"]


def test_legacy_v1_wal_reads_and_upgrades_on_append(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    wal = tmp_path / "s.npz.wal"
    wal.write_bytes(
        MAGIC_V1
        + encode_record(
            {"op": "put", "key": "v1", "vector": [3, 3, 3, 3], "payload": None},
            version=1,
        )
    )

    loaded = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert "v1" in loaded
    loaded.put("new", [4, 4, 4, 4])

    assert wal.read_bytes().startswith(MAGIC)
    again = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)
    assert {"seed", "v1", "new"} <= set(again.keys())


def test_group_commit_fsyncs_once(tmp_path, monkeypatch):
    import mycelium.store.wal as wal_module

    calls = []
    monkeypatch.setattr(wal_module.os, "fsync", lambda handle: calls.append(handle))
    store = MyceliumKV(
        4,
        path=tmp_path / "batch.npz",
        auto_flush=False,
        fsync=True,
    )
    store.put_many(
        [f"k{i}" for i in range(100)],
        np.zeros((100, 4)),
    )
    assert len(calls) == 1

    calls.clear()
    for i in range(10):
        store.put(f"p{i}", [i, i, i, i])
    assert len(calls) == 10


def test_legacy_json_wal_replays(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    (tmp_path / "s.npz.wal").write_text(
        '{"op":"put","key":"legacy","vector":[3,3,3,3],"payload":null}\n',
        encoding="utf-8",
    )

    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert "legacy" in loaded
    assert np.allclose(loaded.get("legacy")[0], [3, 3, 3, 3])


def test_legacy_wal_keeps_appending_json(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    wal_path = tmp_path / "s.npz.wal"
    wal_path.write_text(
        '{"op":"put","key":"legacy","vector":[3,3,3,3],"payload":null}\n',
        encoding="utf-8",
    )
    store.put("new", [4, 4, 4, 4])

    assert wal_path.read_text(encoding="utf-8").count("\n") == 2
    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert {"seed", "legacy", "new"} <= set(loaded.keys())


def _six_frame_wal_with_corrupt_third(tmp_path):
    """Snapshot + six 30-byte put frames; frame 3's length prefix is damaged."""
    store = MyceliumKV(2, path=tmp_path / "s.npz", auto_flush=False, fsync=False)
    store.put("seed", [0.0, 0.0])
    store.flush()
    frames = [
        encode_record(
            {
                "op": "put",
                "key": f"k{i}",
                "vector": [float(i), 0.5],
                "payload": {"i": i},
            }
        )
        for i in range(6)
    ]
    for i in range(6):
        store.put(f"k{i}", [float(i), 0.5], {"i": i})
    wal = tmp_path / "s.npz.wal"
    raw = bytearray(wal.read_bytes())
    assert raw == MAGIC + b"".join(frames)
    start = len(MAGIC) + len(frames[0]) + len(frames[1])
    raw[start : start + 4] = struct.pack("<I", 0xFFFFFFF0)
    wal.write_bytes(raw)
    return wal, start, len(raw) - start


def test_corrupt_middle_frame_reports_repair(tmp_path):
    """Issue #41: a dropped tail must be visible, not silent data loss."""
    wal, start, removed = _six_frame_wal_with_corrupt_third(tmp_path)
    assert removed == len(wal.read_bytes()) - start

    loaded = MyceliumKV.load(tmp_path / "s.npz", auto_flush=False, fsync=False)

    assert loaded.keys() == ["seed", "k0", "k1"]
    assert loaded.wal_repair == {
        "truncated_bytes": removed,
        "dropped_frames": 3,
        "keys": ["k3", "k4", "k5"],
    }
    assert wal.stat().st_size == start
    loaded.put("after", [9.0, 9.0])
    assert "after" in MyceliumKV.load(
        tmp_path / "s.npz", auto_flush=False, fsync=False
    )


def test_read_records_exposes_repair_report(tmp_path):
    wal, _, removed = _six_frame_wal_with_corrupt_third(tmp_path)
    report = {}

    records = list(read_records(wal, repair=True, report=report))

    assert [record["key"] for record in records] == ["k0", "k1"]
    assert report == {
        "truncated_bytes": removed,
        "dropped_frames": 3,
        "keys": ["k3", "k4", "k5"],
    }


def test_db_verify_is_degraded_after_wal_repair_until_acknowledged(tmp_path):
    _, _, removed = _six_frame_wal_with_corrupt_third(tmp_path)
    expected = {
        "truncated_bytes": removed,
        "dropped_frames": 3,
        "keys": ["k3", "k4", "k5"],
    }

    db = MyceliumDB.open(tmp_path / "s.npz")
    try:
        report = db.verify()
        assert report["ok"] is False
        assert report["degraded"] is True
        assert report["wal"]["repaired"] == expected
        assert report["wal"]["acknowledged"] is False
        assert db.stats()["wal"]["repaired"] == expected

        assert db.acknowledge_repair() == expected
        after = db.verify()
        assert after["ok"] is True
        assert after["wal"]["repaired"] == expected
        assert after["wal"]["acknowledged"] is True
    finally:
        db.close()


def test_clean_wal_reports_no_repair(tmp_path):
    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    store.flush()
    store.put("b", [2, 2, 2, 2])

    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert loaded.wal_repair is None

    db = MyceliumDB.open(tmp_path / "s.npz")
    try:
        report = db.verify()
        assert report["ok"] is True
        assert report["wal"]["repaired"] is None
        assert db.stats()["wal"]["repaired"] is None
    finally:
        db.close()


def test_torn_legacy_line_reports_repair(tmp_path):
    store = _store(tmp_path)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    wal = tmp_path / "s.npz.wal"
    wal.write_bytes(
        b'{"op":"put","key":"legacy","vector":[3,3,3,3],"payload":null}\n'
        b'{"op":"put","key":"half","vector":[2,2'
    )

    report = {}
    records = list(read_records(wal, repair=True, report=report))

    assert [record["key"] for record in records] == ["legacy"]
    assert report["truncated_bytes"] == 38
    assert report["dropped_frames"] == 0
    assert report["keys"] == []


def test_payload_encoder_matches_json_dumps_bytes():
    """The flat fast lane must reproduce the canonical bytes exactly."""
    import struct

    from mycelium.store.wal import _write_payload

    def encoded(payload):
        out = bytearray()
        _write_payload(out, payload)
        return bytes(out)

    def expected(payload):
        raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
        return struct.pack("<I", len(raw)) + raw

    payloads = [
        {},
        {"a": 1},
        {"a": "x", "b": 2.5, "c": None, "d": True, "e": False},
        {"a": ""},
        {"a": "quote\"back\\slash", "b": "tab\tnl\n"},
        {"a": "unicode \u00e9\u4e2d", "b": "ctrl\x01\x1f\x7f"},
        {"a": -0.0, "b": 0.1, "c": 1e300, "d": 5e-324},
        {"a": 2**70, "b": -(2**70)},
        {"a": [1, True], "b": {"nested": None}},
        {1: "int key"},
        {"a": [], "b": {}},
    ]
    for payload in payloads:
        assert encoded(payload) == expected(payload), payload

    for value in (float("inf"), float("-inf"), float("nan")):
        with pytest.raises(ValueError):
            encoded({"a": value})


def test_payload_encoder_matches_canonical_json_for_scalars():
    """The cached encoder must reproduce ``json.dumps`` bytes exactly.

    Numbers use ``str`` instead of the bound ``__repr__``, so the tricky
    spellings (exponent forms, ``-0.0``, integers past the float range) are
    pinned here rather than trusted.
    """
    payload = {
        "float_exp": 1e16,
        "float_small": 1e-07,
        "float_neg_zero": -0.0,
        "float_plain": 380.08,
        "int_big": 2**63 - 1,
        "int_neg": -(2**31),
        "int_zero": 0,
        "text": "caf\u00e9 \\ \" \x01",
        "null": None,
        "yes": True,
        "no": False,
    }
    frame = encode_record(
        {"op": "put", "key": "k", "vector": [0, 0, 0, 0], "payload": payload}
    )
    record = decode_record(frame[8:])
    assert record["payload"] == payload
    expected = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    assert expected.encode("utf-8") in frame


def test_small_vector_path_rejects_coordinates_past_float32():
    """A float64 coordinate past the float32 range is a validation error.

    The small-vector path packs the raw doubles with ``struct``, so an
    overflowing coordinate would otherwise surface as an ``OverflowError``
    instead of the store's normal non-finite ``ValueError``.
    """
    record = {"op": "put", "key": "k", "payload": None}
    with pytest.raises(ValueError, match="non-finite"):
        encode_record({**record, "vector": np.array([1e300, 0.0])})
    with pytest.raises(ValueError, match="non-finite"):
        encode_record({**record, "vector": np.array([np.inf, 0.0])})
