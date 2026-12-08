"""Tests for the append-only write-ahead log."""

import numpy as np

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
    with open(tmp_path / "s.npz.wal", "a", encoding="utf-8") as handle:
        handle.write('{"op":"put","key":"c"')

    loaded = MyceliumKV.load(tmp_path / "s.npz", fsync=False)
    assert "b" in loaded
    assert "c" not in loaded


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
