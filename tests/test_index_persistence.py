import numpy as np

from mycelium import MyceliumDB


def _fill(path, count=512):
    rng = np.random.default_rng(11)
    vectors = rng.normal(size=(count, 16)).astype(np.float32)
    db = MyceliumDB(
        path, dim=16, index="e8ivf", compact=True, fsync=False, auto_flush=False
    )
    db.put_many([str(i) for i in range(count)], vectors.tolist())
    db.flush()
    return db, vectors


def test_compact_ivf_index_is_persisted_and_loaded(tmp_path):
    path = tmp_path / "db.npz"
    db, vectors = _fill(path)
    try:
        with np.load(path) as before:
            assert "idx_codes" not in before.files
        info = db.warm_index()
        assert info["built"] is True
        with np.load(path) as after:
            assert "idx_codes" in after.files
            assert "idx_centroids" in after.files
            assert "idx_list_offsets" in after.files
            assert "idx_list_ids" in after.files
    finally:
        db.close()

    reopened = MyceliumDB(path, dim=16, index="e8ivf", nprobe=4)
    try:
        assert reopened.store._index is not None
        assert reopened.store._dirty is False
        assert reopened.stats()["index_ready"] is True
        hits = reopened.search(vectors[0], k=3)
        assert hits[0].key == "0"
    finally:
        reopened.close()


def test_open_warm_index_builds_and_persists(tmp_path):
    path = tmp_path / "db.npz"
    db, vectors = _fill(path)
    db.close()

    warmed = MyceliumDB(path, dim=16, index="e8ivf", nprobe=4, warm_index=True)
    warmed.close()
    with np.load(path) as archive:
        assert "idx_codes" in archive.files

    readonly = MyceliumDB(path, dim=16, readonly=True)
    try:
        assert readonly.store._index is not None
        assert readonly.stats()["index_ready"] is True
        assert readonly.search(vectors[0], k=1)[0].key == "0"
    finally:
        readonly.close()
