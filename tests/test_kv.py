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


def test_lazy_decoded_vectors_rows_chunks_and_dtype():
    from mycelium.store.codecs import make_codec
    from mycelium.store.kv import _LazyDecodedVectors

    rng = np.random.default_rng(22)
    vectors = rng.normal(size=(19, 8))
    codec = make_codec("packed-residual-e8", 8, 6, 5)
    codec.fit(vectors)
    codes = codec.encode_batch(vectors)
    expected = codec.decode_batch(codes)
    lazy = _LazyDecodedVectors(codes, codec)
    assert len(lazy) == 19 and bool(lazy)
    assert lazy.dtype == np.dtype(np.float64)
    np.testing.assert_array_equal(lazy[0], expected[0])
    np.testing.assert_array_equal(lazy[-1], expected[-1])
    np.testing.assert_array_equal(np.asarray(lazy), expected)
    assert len(lazy[2:11:2]) == 5
    for offset, position in enumerate(range(2, 11, 2)):
        np.testing.assert_array_equal(lazy[2:11:2][offset], expected[position])
    np.testing.assert_array_equal(np.asarray(lazy.to_list()), expected)
    np.testing.assert_array_equal(np.asarray(list(lazy)), expected)
    cast = _LazyDecodedVectors(codes, codec, dtype=np.float32)
    assert cast[0].dtype == np.float32
    np.testing.assert_allclose(cast.to_list(), expected.astype(np.float32))
    with pytest.raises(TypeError):
        lazy[True]
    with pytest.raises(IndexError):
        lazy[19]
    missing = _LazyDecodedVectors([None], codec)
    with pytest.raises(ValueError, match="missing compact code"):
        missing[0]
    with pytest.raises(ValueError, match="missing compact code"):
        missing.to_list()
    selected = lazy.rows_at([5, 1, 5, 0])
    for offset, position in enumerate([5, 1, 5, 0]):
        np.testing.assert_array_equal(selected[offset], expected[position])
    with pytest.raises(IndexError):
        lazy.rows_at([19])


def test_graph_snapshot_vectors_load_lazily(tmp_path, monkeypatch):
    import mycelium.store.kv as kv_module

    class _FakeGraph:
        persist_q8 = False

        def __init__(self, dim, **kwargs):
            self.dim = dim
            self._payloads = []
            self._length = 0

        def fit(self, vectors):
            return self

        def add(self, vectors, payloads=None):
            self._length += len(vectors)
            return self

        def add_matrix(self, matrix, payloads=None, keep_vectors=True):
            return self.add(matrix, payloads)

        def set_vector_rows(self, rows):
            return None

        def warm(self):
            return None

        def state_dict(self):
            return {
                "type": "graph",
                "index_blob": np.array([1], dtype=np.uint8),
            }

        def load_state(self, meta, arrays, vectors, payloads):
            assert arrays["index_blob"].size == 1
            self._payloads = list(payloads)
            self._length = len(payloads)
            return self

        def search(self, query, k=1, **kwargs):
            return ([0], [0.0])

        def search_batch(self, queries, k=1, **kwargs):
            return [([0], [0.0]) for _ in queries]

    monkeypatch.setattr(kv_module, "GraphIndex", _FakeGraph)
    path = tmp_path / "fake-graph.npz"
    rng = np.random.default_rng(23)
    vectors = rng.normal(size=(6, 8))
    keys = [f"k{index}" for index in range(6)]
    store = MyceliumKV(
        8,
        index="graph",
        compact=True,
        path=path,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    store.put_many(keys, vectors, [{"index": index} for index in range(6)])
    store._ensure_index()
    store.flush()

    loaded = MyceliumKV.load(path, log=False)
    assert isinstance(loaded._vectors, kv_module._LazyDecodedVectors)
    assert loaded.index_name == "graph"
    assert loaded.keys() == keys
    np.testing.assert_allclose(loaded.get("k3")[0], vectors[3], atol=1e-2)
    assert loaded.get("k3")[1] == {"index": 3}
    assert isinstance(loaded._vectors, kv_module._LazyDecodedVectors)
    assert loaded.nearest(vectors[0], k=2)[0].key == "k0"
    filtered = loaded.nearest(vectors[2], k=2, keys=["k0", "k2"])[0]
    assert filtered.key == "k2"
    batch = loaded.nearest_batch_keys([vectors[2]], k=2, keys=["k0", "k2"])
    assert batch[0][0].key == "k2"
    assert isinstance(loaded._vectors, kv_module._LazyDecodedVectors)

    writable = MyceliumKV.load(path, log=False)
    assert isinstance(writable._vectors, kv_module._LazyDecodedVectors)
    writable.put("extra", vectors[0], {"extra": True})
    assert isinstance(writable._vectors, list)
    assert writable.get("extra")[1] == {"extra": True}

    closed = MyceliumKV.load(path, log=False, auto_flush=False, fsync=False)
    assert isinstance(closed._vectors, kv_module._LazyDecodedVectors)
    assert closed.flush() == path
    assert isinstance(closed._vectors, kv_module._LazyDecodedVectors)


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
