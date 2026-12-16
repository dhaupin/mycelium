import numpy as np
import pytest

from mycelium import MyceliumDB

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


def test_graph_rejects_unknown_options():
    from mycelium.store import GraphIndex

    with pytest.raises(TypeError):
        GraphIndex(8, unknown=1)
    with pytest.raises(ValueError):
        GraphIndex(8, m=0)
