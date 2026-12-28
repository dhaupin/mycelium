import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.store import MyceliumKV

# Optional graph-index tests need faiss-cpu; skip this module when faiss is absent.
pytest.importorskip("faiss")


def _fill(path, count=2000, dim=8):
    rng = np.random.default_rng(7)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    db = MyceliumDB(
        path, dim=dim, index="graph", compact=True, fsync=False, auto_flush=False
    )
    db.put_many([str(i) for i in range(count)], vectors.tolist())
    return db, vectors


def test_graph_search_batch_and_persistence(tmp_path):
    path = tmp_path / "graph.myc"
    db, vectors = _fill(path)
    db.warm_index()
    assert db.store.index_name == "graph"
    hits = db.search(vectors[0], k=5)
    assert hits[0].key == "0"
    batch = db.store.nearest_batch([vectors[0], vectors[1]], k=3)
    assert [match.key for match in batch[0]][0] == "0"
    assert [match.key for match in batch[1]][0] == "1"
    db_batch = db.search_batch([vectors[0], vectors[1]], k=3)
    assert [match.key for match in db_batch[0]][0] == "0"
    assert [match.key for match in db_batch[1]][0] == "1"
    db.close()

    reopened = MyceliumDB(path, dim=8, readonly=True)
    try:
        assert reopened.store.index_name == "graph"
        hits = reopened.search(vectors[0], k=5)
        assert hits[0].key == "0"
    finally:
        reopened.close()


def test_graph_load_vectors_lazily_until_needed(tmp_path):
    from mycelium.store.kv import _LazyDecodedVectors

    path = tmp_path / "graph-lazy.myc"
    db, vectors = _fill(path)
    db.warm_index()
    db.close()

    store = MyceliumKV.load(path, log=False)
    assert isinstance(store._vectors, _LazyDecodedVectors)
    np.testing.assert_allclose(store.get("5")[0], vectors[5], atol=5e-3)
    assert store.nearest(vectors[0], k=3)[0].key == "0"
    assert isinstance(store._vectors, _LazyDecodedVectors)
    assert store.nearest(vectors[1], k=2, keys=["0", "1", "2"])[0].key == "1"
    assert store.nearest_batch_keys(
        [vectors[1]], k=2, keys=["0", "1", "2"]
    )[0][0].key == "1"
    assert isinstance(store._vectors, _LazyDecodedVectors)

    mutable = MyceliumKV.load(path, log=False)
    assert isinstance(mutable._vectors, _LazyDecodedVectors)
    mutable.put("extra", vectors[0], {"tag": "extra"})
    assert isinstance(mutable._vectors, list)
    assert mutable.nearest(vectors[0], k=1)[0].key in ("0", "extra")

    reopened = MyceliumDB(path, dim=8, readonly=False, log=False)
    try:
        assert isinstance(reopened.store._vectors, _LazyDecodedVectors)
    finally:
        reopened.close()


def test_graph_load_without_vectors(tmp_path):
    path = tmp_path / "graph-index-only.myc"
    db, vectors = _fill(path)
    db.warm_index()
    db.close()

    store = MyceliumKV.load(path, load_vectors=False)
    assert store.vectors_loaded is False
    assert store._vectors == []
    hits = store.nearest(vectors[0], k=5)
    assert hits[0].key == "0"
    with pytest.raises(ValueError):
        store.get("0")
    with pytest.raises(ValueError):
        store.nearest(vectors[0], keys=["0"])


def test_graph_efficiency_profile_persists(tmp_path):
    path = tmp_path / "graph-m8.myc"
    rng = np.random.default_rng(11)
    vectors = rng.normal(size=(500, 8)).astype(np.float32)
    db = MyceliumDB(
        path,
        dim=8,
        index="graph",
        m=8,
        ef_construction=128,
        ef_search=256,
        compact=True,
        fsync=False,
        auto_flush=False,
    )
    db.put_many([str(index) for index in range(len(vectors))], vectors.tolist())
    db.warm_index()
    assert db.store._index.m == 8
    assert db.store._index.ef_construction == 128
    assert db.store._index.ef_search == 256
    db.close()

    reopened = MyceliumDB(path, dim=8, readonly=True)
    try:
        assert reopened.store._index.m == 8
        assert reopened.store._index.ef_construction == 128
        assert reopened.store._index.ef_search == 256
        assert reopened.search(vectors[0], k=3)[0].key == "0"
    finally:
        reopened.close()


def test_graph_rejects_unknown_options():
    from mycelium.store import GraphIndex

    with pytest.raises(TypeError):
        GraphIndex(8, unknown=1)
    with pytest.raises(ValueError):
        GraphIndex(8, m=0)
