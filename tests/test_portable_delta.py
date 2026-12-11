"""Tests for Python reading Node MYCS3 snapshots plus MYCD3 deltas."""

import binascii
import json
import struct
import subprocess
from pathlib import Path

import numpy as np
import pytest

from mycelium.db import MyceliumDB
from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable
from mycelium.store import MyceliumKV
from mycelium.store.delta import MAGIC


def _base(tmp_path):
    rng = np.random.default_rng(31)
    store = MyceliumKV(
        16,
        compact=True,
        path=tmp_path / "base.npz",
        auto_flush=False,
        fsync=False,
    )
    store.put_many([f"k{index}" for index in range(3)], rng.normal(size=(3, 16)))
    store.save()
    output = tmp_path / "base.mycs"
    export_snapshot(store.path, output, fsync=False)
    return output, rng


def _record(op, key, vector=None, payload=None):
    key_bytes = key.encode("utf-8")
    payload_bytes = b"" if op == 2 else json.dumps(payload or {}).encode("utf-8")
    body_bytes = (
        b""
        if op == 2
        else np.asarray(vector, dtype="<f4").tobytes()
    )
    dim = 0 if op == 2 else len(vector)
    header = struct.pack("<BHII", op, len(key_bytes), len(payload_bytes), dim)
    body = header + key_bytes + payload_bytes + body_bytes
    return body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)


def _write_delta(path, records):
    path.write_bytes(MAGIC + b"".join(records))


def test_portable_replays_puts_and_tombstones(tmp_path):
    output, rng = _base(tmp_path)
    new_vector = rng.normal(size=16)
    replacement = rng.normal(size=16)
    removed = rng.normal(size=16)
    _write_delta(
        tmp_path / "base.mycs.delta",
        [
            _record(1, "k3", new_vector, {"text": "k3"}),
            _record(2, "k1"),
            _record(1, "k1", replacement, {"text": "k1-new"}),
            _record(1, "k4", removed),
            _record(2, "k4"),
        ],
    )

    snapshot = load_portable(output)
    assert snapshot.format == "MYCS3"
    assert snapshot.delta_version == 3
    assert snapshot.delta_records == 5
    assert snapshot.delta_deletes == 2
    assert snapshot.keys() == ["k0", "k2", "k3", "k1"]
    assert snapshot.count == 4
    assert "k4" not in snapshot
    assert np.allclose(snapshot.get("k1")[0], replacement, atol=0.1)
    assert snapshot.nearest(new_vector, 1)[0].key == "k3"

    store = snapshot.to_store()
    assert len(store) == 4
    assert store.keys() == snapshot.keys()
    assert store.nearest(new_vector, 1)[0].key == "k3"

    rebuilt = tmp_path / "rebuilt.npz"
    store.save(rebuilt)
    assert MyceliumKV.load(rebuilt).keys() == snapshot.keys()


def test_merged_delta_equals_one_writer(tmp_path):
    output, rng = _base(tmp_path)
    records_a = [
        _record(1, f"a{index}", rng.normal(size=16), {"branch": "a"})
        for index in range(5)
    ]
    records_b = [
        _record(1, f"b{index}", rng.normal(size=16), {"branch": "b"})
        for index in range(5)
    ]
    _write_delta(tmp_path / "a.delta", records_a)
    _write_delta(tmp_path / "b.delta", records_b)
    merged = tmp_path / "base.mycs.delta"
    merged.write_bytes(
        (tmp_path / "a.delta").read_bytes()
        + (tmp_path / "b.delta").read_bytes()[len(MAGIC) :]
    )

    single_base = tmp_path / "single.mycs"
    single_base.write_bytes(output.read_bytes())
    _write_delta(tmp_path / "single.mycs.delta", records_a + records_b)

    merged_snapshot = load_portable(output)
    single_snapshot = load_portable(single_base)
    assert merged_snapshot.keys() == single_snapshot.keys()
    assert merged_snapshot.codes == single_snapshot.codes
    for query in (rng.normal(size=16), rng.normal(size=16), rng.normal(size=16)):
        assert [hit.key for hit in merged_snapshot.nearest(query, 5)] == [
            hit.key for hit in single_snapshot.nearest(query, 5)
        ]


def test_git_merge_driver_concatenates_journals(tmp_path):
    first = _record(1, "a", np.zeros(16), {"branch": "a"})
    second = _record(1, "b", np.ones(16), {"branch": "b"})
    ours = tmp_path / "ours.delta"
    theirs = tmp_path / "theirs.delta"
    _write_delta(ours, [first])
    _write_delta(theirs, [second])
    base = tmp_path / "base.delta"
    script = Path(__file__).resolve().parents[1] / "scripts" / "merge-myc-delta.sh"

    subprocess.run(
        ["sh", str(script), str(base), str(ours), str(theirs)],
        check=True,
    )
    assert ours.read_bytes() == MAGIC + first + second


def test_duplicate_keys_are_counted_and_last_wins(tmp_path):
    output, rng = _base(tmp_path)
    first = rng.normal(size=16)
    second = rng.normal(size=16)
    _write_delta(
        tmp_path / "base.mycs.delta",
        [
            _record(1, "k1", first, {"who": "A"}),
            _record(1, "k1", second, {"who": "B"}),
        ],
    )

    snapshot = load_portable(output)
    assert snapshot.delta_duplicates == 1
    assert snapshot.delta_duplicate_records == 1
    assert snapshot.keys() == ["k0", "k1", "k2"]
    assert snapshot.get("k1")[1] == {"who": "B"}

    database = MyceliumDB.open_portable(output)
    assert database.stats()["delta"]["duplicates"] == 1
    assert database.verify()["snapshot"]["delta_duplicates"] == 1


def test_repeated_append_replaces_a_key(tmp_path):
    output, rng = _base(tmp_path)
    snapshot = load_portable(output)
    snapshot.append([{"key": "k1", "vector": rng.normal(size=16), "payload": {"n": 1}}])
    snapshot.append([{"key": "k1", "vector": rng.normal(size=16), "payload": {"n": 2}}])

    assert snapshot.keys().count("k1") == 1
    assert snapshot.get("k1")[1] == {"n": 2}
    assert snapshot.delta_duplicates == 1
    assert snapshot.delta_duplicate_records == 1


def test_empty_delta_sidecar_is_an_empty_journal(tmp_path):
    output, _ = _base(tmp_path)
    (tmp_path / "base.mycs.delta").write_bytes(b"")

    snapshot = load_portable(output)
    assert snapshot.count == 3
    assert snapshot.delta_version == 3
    assert snapshot.delta_records == 0
    assert snapshot.delta_deletes == 0
    assert snapshot.keys() == ["k0", "k1", "k2"]


def test_portable_delta_checksum_and_truncation(tmp_path):
    output, _ = _base(tmp_path)
    delta = tmp_path / "base.mycs.delta"
    _write_delta(delta, [_record(2, "k0")])

    corrupt = bytearray(delta.read_bytes())
    corrupt[-1] ^= 0xFF
    delta.write_bytes(corrupt)
    with pytest.raises(ValueError, match="checksum"):
        load_portable(output)

    _write_delta(delta, [_record(2, "k0")])
    delta.write_bytes(delta.read_bytes()[:-3])
    with pytest.raises(ValueError, match="truncated"):
        load_portable(output)


def test_from_portable_and_db_facade(tmp_path):
    output, _ = _base(tmp_path)
    _write_delta(tmp_path / "base.mycs.delta", [_record(2, "k0")])

    store = MyceliumKV.from_portable(output)
    assert store.keys() == ["k1", "k2"]
    assert "k0" not in store

    database = MyceliumDB.open_portable(output)
    assert len(database) == 2
    assert database.keys() == ["k1", "k2"]
    assert "k0" not in database
