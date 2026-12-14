"""T174: WAL damage is reported by read-only readers and failed appends roll back."""

import errno
import struct

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.store import MyceliumKV
from mycelium.store.wal import MAGIC, append_records, read_records


def _seed(path):
    with MyceliumDB.open(path, dim=4, compact=False, auto_flush=False) as db:
        db.put("seed", np.zeros(4), {"seed": True})
        db.flush()


def _append_puts(path, keys):
    append_records(
        path.with_name(path.name + ".wal"),
        [
            {
                "op": "put",
                "key": key,
                "vector": [float(index), 1.0, 2.0, 3.0],
                "payload": {"i": index},
            }
            for index, key in enumerate(keys)
        ],
    )


def _corrupt_body(path, frame_index=0):
    wal = path.with_name(path.name + ".wal")
    raw = bytearray(wal.read_bytes())
    offset = len(MAGIC)
    for _ in range(frame_index):
        length = struct.unpack("<I", raw[offset : offset + 4])[0]
        offset += 8 + length
    length = struct.unpack("<I", raw[offset : offset + 4])[0]
    assert length
    raw[offset + 8 + length - 1] ^= 0x01
    wal.write_bytes(raw)
    return wal


def test_writable_open_rejects_a_checksum_failure(tmp_path):
    path = tmp_path / "db.npz"
    _seed(path)
    _append_puts(path, ["a", "b", "c"])
    _corrupt_body(path, frame_index=1)

    with MyceliumDB.open(path, dim=4, compact=False) as db:
        assert db.keys() == ["seed", "a"]
        repair = db.stats()["wal"]["repaired"]
        assert repair["reason"] == "checksum"
        assert repair["truncated_bytes"] > 0
        assert repair["keys"] == ["c"]
        assert db.verify()["ok"] is False
        assert db.acknowledge_repair() == repair
        assert db.verify()["ok"] is True


def test_readonly_open_reports_deferred_damage_without_repairing(tmp_path):
    path = tmp_path / "db.npz"
    _seed(path)
    _append_puts(path, ["a", "b", "c"])
    wal = _corrupt_body(path, frame_index=1)
    before = wal.read_bytes()

    with MyceliumDB.open(path, dim=4, compact=False, readonly=True) as db:
        assert db.keys() == ["seed", "a"]
        repair = db.stats()["wal"]["repaired"]
        assert repair == {
            "truncated_bytes": 0,
            "dropped_frames": 1,
            "keys": ["c"],
            "reason": "checksum",
            "deferred": True,
        }
        assert db.verify()["ok"] is False

    assert wal.read_bytes() == before


def test_writable_open_after_readonly_deferred_repairs(tmp_path):
    path = tmp_path / "db.npz"
    _seed(path)
    _append_puts(path, ["a", "b", "c"])
    _corrupt_body(path, frame_index=1)

    with MyceliumDB.open(path, dim=4, compact=False, readonly=True) as db:
        assert db.stats()["wal"]["repaired"]["deferred"] is True

    with MyceliumDB.open(path, dim=4, compact=False) as db:
        assert db.stats()["wal"]["repaired"].get("deferred") is not True
        assert db.acknowledge_repair()
        assert db.verify()["ok"] is True

    with MyceliumDB.open(path, dim=4, compact=False) as db:
        assert db.stats()["wal"]["repaired"] is None


def test_read_records_reports_deferred_damage(tmp_path):
    wal = tmp_path / "bad.wal"
    wal.write_bytes(b"not a mycelium wal")
    report = {}

    assert list(read_records(wal, repair=False, report=report)) == []
    assert report == {
        "truncated_bytes": 0,
        "dropped_frames": 0,
        "keys": [],
        "reason": "magic",
        "deferred": True,
    }
    assert wal.read_bytes() == b"not a mycelium wal"


def test_readonly_open_reports_a_torn_tail(tmp_path):
    path = tmp_path / "db.npz"
    _seed(path)
    _append_puts(path, ["a", "b"])
    wal = path.with_name(path.name + ".wal")
    raw = wal.read_bytes()
    wal.write_bytes(raw[:-3])
    before = wal.read_bytes()

    with MyceliumDB.open(path, dim=4, compact=False, readonly=True) as db:
        repair = db.stats()["wal"]["repaired"]
        assert repair["deferred"] is True
        assert repair["truncated_bytes"] == 0
        assert db.verify()["ok"] is False

    assert wal.read_bytes() == before


def test_failed_wal_append_rolls_back(tmp_path, monkeypatch):
    import mycelium.store.wal as wal_module

    path = tmp_path / "db.npz"
    store = MyceliumKV(4, path=path, auto_flush=False, fsync=True)
    store.put("seed", [0, 0, 0, 0])
    store.flush()
    wal = path.with_name(path.name + ".wal")
    before = wal.stat().st_size

    real_fsync = wal_module.os.fsync
    calls = []

    def fail_once(fd):
        calls.append(fd)
        if len(calls) == 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_fsync(fd)

    monkeypatch.setattr(wal_module.os, "fsync", fail_once)
    with pytest.raises(OSError, match="No space left on device"):
        store.put("unacked", [9, 9, 9, 9])

    assert "unacked" not in store
    assert wal.stat().st_size == before

    monkeypatch.setattr(wal_module.os, "fsync", real_fsync)
    reopened = MyceliumKV.load(path, fsync=False)
    assert "unacked" not in reopened
