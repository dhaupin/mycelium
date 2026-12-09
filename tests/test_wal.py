"""Tests for the append-only write-ahead log."""

import numpy as np

from mycelium import MyceliumDB
from mycelium.store import MyceliumKV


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


def test_binary_wal_starts_with_magic(tmp_path):
    from mycelium.store.wal import MAGIC

    store = _store(tmp_path)
    store.put("a", [1, 1, 1, 1])
    raw = (tmp_path / "s.npz.wal").read_bytes()
    assert raw.startswith(MAGIC)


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
