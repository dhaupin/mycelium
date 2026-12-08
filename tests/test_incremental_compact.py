"""Tests for incremental compact persistence."""

import json

import numpy as np
import pytest

from mycelium.store import MyceliumKV
from mycelium.store.packed import PackedResidualE8Codec


def _store(tmp_path, count, name="c.npz", **kwargs):
    rng = np.random.default_rng(2)
    data = rng.normal(size=(count, 16))
    keys = [f"k{i}" for i in range(count)]
    store = MyceliumKV(
        16,
        index="flat",
        compact=True,
        path=tmp_path / name,
        auto_flush=False,
        fsync=False,
        **kwargs,
    )
    store.put_many(keys, data)
    store.save(tmp_path / name)
    return store, data, keys


def test_incremental_put_encodes_only_new_codes(tmp_path):
    store, _, _ = _store(tmp_path, 300)
    before = [id(code) for code in store._codes]
    rng = np.random.default_rng(3)
    new = rng.normal(size=(50, 16))
    store.put_many([f"n{i}" for i in range(50)], new)

    assert len(store._codes) == 350
    assert all(id(store._codes[i]) == before[i] for i in range(300))
    assert all(store._codes[i] is not None for i in range(300, 350))
    operations = [
        json.loads(line)["op"]
        for line in store.log_path.read_text().splitlines()
    ]
    assert operations[-1] == "put_many_code"


def test_code_wal_replays_without_flush(tmp_path):
    store, _, _ = _store(tmp_path, 100)
    rng = np.random.default_rng(4)
    new = rng.normal(size=16)
    store.put("new", new)

    operations = [
        json.loads(line)["op"]
        for line in store.log_path.read_text().splitlines()
    ]
    assert operations[-1] == "put_code"

    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    assert len(loaded) == 101
    assert loaded._codec is not None
    assert len(loaded._codes) == 101
    vector, _ = loaded.get("new")
    assert np.mean((vector - new) ** 2) < 0.01
    assert loaded.nearest(new, k=1)[0].key == "new"


def test_incremental_flush_does_not_refit(tmp_path, monkeypatch):
    store, _, _ = _store(tmp_path, 200)

    def fail(self, vectors):
        raise AssertionError("flush refit the codec")

    monkeypatch.setattr(PackedResidualE8Codec, "fit", fail)
    rng = np.random.default_rng(5)
    store.put_many([f"n{i}" for i in range(20)], rng.normal(size=(20, 16)))
    store.save(tmp_path / "c.npz")

    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    assert len(loaded) == 220
    assert len(loaded._codes) == 220


def test_wal_threshold_compacts(tmp_path):
    path = tmp_path / "c.npz"
    rng = np.random.default_rng(6)
    data = rng.normal(size=(30, 16))
    store = MyceliumKV(
        16,
        index="flat",
        compact=True,
        path=path,
        auto_flush=False,
        fsync=False,
        wal_limit_bytes=1200,
    )
    for index in range(30):
        store.put(f"k{index}", data[index])

    assert path.exists()
    assert len(store) == 30
    loaded = MyceliumKV.load(path, fsync=False)
    assert len(loaded) == 30
    assert len(loaded._codes) == 30


def test_delete_keeps_codes_aligned(tmp_path):
    store, data, _ = _store(tmp_path, 100)
    store.put("x", data[0])
    store.delete("k0")

    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    assert len(loaded) == 100
    assert "k0" not in loaded
    assert "x" in loaded
    assert len(loaded._codes) == 100
    assert all(code is not None for code in loaded._codes)


def test_load_compact_as_exact_replays_code_wal(tmp_path):
    store, _, _ = _store(tmp_path, 50)
    rng = np.random.default_rng(8)
    new = rng.normal(size=16)
    store.put("new", new)

    loaded = MyceliumKV.load(tmp_path / "c.npz", compact=False, fsync=False)
    assert loaded.compact is False
    assert loaded._codec is not None
    assert loaded._codes is None
    assert len(loaded) == 51
    vector, _ = loaded.get("new")
    assert np.mean((vector - new) ** 2) < 0.01


def test_update_replaces_code(tmp_path):
    store, _, _ = _store(tmp_path, 50)
    old_code = store._codes[0]
    rng = np.random.default_rng(7)
    new = rng.normal(size=16)
    store.put("k0", new)

    assert store._codes[0] != old_code
    loaded = MyceliumKV.load(tmp_path / "c.npz", fsync=False)
    vector, _ = loaded.get("k0")
    assert np.mean((vector - new) ** 2) < 0.01
