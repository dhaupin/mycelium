"""Tests for the persistent KV store."""

import numpy as np
import pytest

from mycelium.store import MyceliumKV


def _data(n=300, dim=16, seed=0):
    rng = np.random.default_rng(seed)
    return rng.normal(0, 1, (n, dim))


def _keys(n):
    return [f"k{i}" for i in range(n)]


def test_put_get_delete():
    store = MyceliumKV(4, index="flat")
    store.put("a", [1, 2, 3, 4], {"tag": "x"})
    vector, payload = store.get("a")
    assert np.allclose(vector, [1, 2, 3, 4])
    assert payload == {"tag": "x"}
    assert len(store) == 1 and "a" in store
    store.delete("a")
    assert len(store) == 0 and "a" not in store
    with pytest.raises(KeyError):
        store.get("a")
    with pytest.raises(KeyError):
        store.delete("a")


def test_update_existing_key():
    store = MyceliumKV(4, index="flat")
    store.put("a", [0, 0, 0, 0], 1)
    store.put("a", [1, 1, 1, 1], 2)
    assert len(store) == 1
    vector, payload = store.get("a")
    assert np.allclose(vector, [1, 1, 1, 1]) and payload == 2


def test_nearest_flat_is_exact():
    data = _data()
    store = MyceliumKV(16, index="flat", auto_flush=False)
    store.put_many(_keys(len(data)), data)
    for query in data[:20]:
        expected = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        hits = store.nearest(query, k=1)
        assert hits[0].key == f"k{expected}"


def test_nearest_key_subset_is_exact():
    data = _data(60, 16, seed=9)
    store = MyceliumKV(16, index="flat", auto_flush=False)
    store.put_many(_keys(len(data)), data)
    subset = ["k3", "k10", "k20", "k30"]
    positions = [int(key[1:]) for key in subset]
    distances = np.sum((data[positions] - data[10]) ** 2, axis=1)
    expected = [subset[int(index)] for index in np.argsort(distances)[:2]]
    assert [match.key for match in store.nearest(data[10], k=2, keys=subset)] == expected


def test_nearest_ann_recall():
    data = _data(400, 16, seed=3)
    queries = _data(40, 16, seed=4)
    store = MyceliumKV(16, index="e8pq", auto_flush=False, candidates=100)
    store.put_many(_keys(len(data)), data)
    hits = 0
    for query in queries:
        truth = set(np.argsort(np.sum((data - query) ** 2, axis=1))[:10])
        found = {int(match.key[1:]) for match in store.nearest(query, k=10)}
        hits += len(truth & found)
    recall = hits / (len(queries) * 10)
    assert recall > 0.8


def test_e8ivf_index():
    data = _data(400, 16, seed=5)
    store = MyceliumKV(
        16, index="e8ivf", auto_flush=False, nlist=8, nprobe=2, candidates=100
    )
    store.put_many(_keys(len(data)), data)
    hits = store.nearest(data[0], k=5)
    assert len(hits) == 5
    assert hits[0].key == "k0"


def test_e8ivf_shares_store_vectors_and_incremental_add():
    data = _data(400, 16, seed=15)
    store = MyceliumKV(
        16, index="e8ivf", auto_flush=False, nlist=8, nprobe=2, candidates=100
    )
    store.put_many(_keys(len(data)), data)
    store.build_index()
    assert store._index._vector_rows is store._vectors
    assert store._index._vector_chunks == []
    extra = data[0] + 0.01
    store.put("extra", extra)
    hits = store.nearest(extra, k=1)
    assert hits[0].key == "extra"


def test_persistence_roundtrip(tmp_path):
    data = _data(120, 16, seed=6)
    store = MyceliumKV(16, index="e8pq", auto_flush=False, candidates=50)
    store.put_many(_keys(len(data)), data, [{"i": i} for i in range(len(data))])
    store.delete("k3")
    store.put("extra", data[0] + 0.1, {"i": 999})
    path = store.save(tmp_path / "store.npz")

    loaded = MyceliumKV.load(path)
    assert loaded.keys() == store.keys()
    assert "k3" not in loaded and "extra" in loaded
    assert loaded.get("extra")[1] == {"i": 999}
    for key in store.keys():
        np.testing.assert_allclose(loaded.get(key)[0], store.get(key)[0], atol=1e-6)
    assert loaded.nearest(data[0], k=3)[0].key == store.nearest(data[0], k=3)[0].key


def test_auto_flush(tmp_path):
    path = tmp_path / "auto.npz"
    store = MyceliumKV(16, index="flat", path=path)
    store.put("a", np.arange(16, dtype=float))
    assert path.exists()
    loaded = MyceliumKV.load(path)
    assert "a" in loaded
    store.delete("a")
    assert "a" not in MyceliumKV.load(path)


def test_put_many_duplicate_keys():
    store = MyceliumKV(4, index="flat", auto_flush=False)
    store.put_many(["a", "a"], [[0, 0, 0, 0], [1, 1, 1, 1]])
    assert len(store) == 1
    assert np.allclose(store.get("a")[0], [1, 1, 1, 1])


def test_warm_snapshot_restores_index(tmp_path):
    data = _data(200, 16, seed=7)
    store = MyceliumKV(
        16, index="e8ivf", auto_flush=False, nlist=4, nprobe=2, candidates=50
    )
    store.put_many(_keys(len(data)), data)
    store.build_index()
    path = store.save(tmp_path / "warm.npz")
    loaded = MyceliumKV.load(path)
    assert loaded._dirty is False
    assert type(loaded._index).__name__ == "E8IVFPQIndex"
    assert loaded.nearest(data[0], k=3)[0].key == "k0"


def test_stale_snapshot_rebuilds(tmp_path):
    data = _data(120, 16, seed=8)
    store = MyceliumKV(16, index="e8pq", auto_flush=False, candidates=50)
    store.put_many(_keys(len(data)), data)
    path = store.save(tmp_path / "cold.npz")
    loaded = MyceliumKV.load(path)
    assert loaded._dirty is True
    assert loaded.nearest(data[0], k=3)[0].key == "k0"


def test_validation():
    with pytest.raises(ValueError):
        MyceliumKV(16, index="d4")
    with pytest.raises(ValueError):
        MyceliumKV(16, index="bogus")
    store = MyceliumKV(4, index="flat")
    with pytest.raises(TypeError):
        store.put(1, [0, 0, 0, 0])
    with pytest.raises(ValueError):
        store.put("a", [0, 0, 0])
    with pytest.raises(ValueError):
        store.nearest([0, 0, 0, 0], k=0)
    assert store.nearest([0, 0, 0, 0]) == []


def test_persist_index_false_rebuilds_on_open_and_compresslevel(tmp_path):
    data = _data(200, 8)
    keys = _keys(200)
    with_store = MyceliumKV(
        8,
        index="e8ivf",
        path=tmp_path / "with.db",
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
        nlist=4,
    )
    with_store.put_many(keys, data)
    with_store._ensure_index()
    with_store._index.warm()
    with_store.flush()
    with_size = (tmp_path / "with.db").stat().st_size

    without = MyceliumKV(
        8,
        index="e8ivf",
        path=tmp_path / "without.db",
        compact=True,
        auto_flush=False,
        log=False,
        fsync=False,
        nlist=4,
        persist_index=False,
        snapshot_compresslevel=1,
    )
    without.put_many(keys, data)
    without._ensure_index()
    without._index.warm()
    without.flush()
    without_size = (tmp_path / "without.db").stat().st_size
    assert without_size < with_size

    reopened = MyceliumKV.load(
        tmp_path / "without.db", index="e8ivf", compact=True, log=False
    )
    assert reopened.persist_index is False
    assert reopened._dirty is True
    assert len(reopened._index) == 0
    reopened._ensure_index()
    assert reopened.nearest(data[3], k=3)
