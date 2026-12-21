"""The default index profile is exact for small stores and compressed at scale."""

import numpy as np

import mycelium.store.kv as kv
from mycelium import MyceliumDB, MyceliumKV


def _data(count, dim=8, seed=0):
    return np.random.default_rng(seed).normal(size=(count, dim))


def _keys(count):
    return [f"k{index}" for index in range(count)]


def test_auto_stays_flat_below_threshold(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 50)
    store = MyceliumKV(8, index="auto", auto_flush=False)
    data = _data(20)
    store.put_many(_keys(len(data)), data)
    store.nearest(data[0], k=3)
    assert store.index_name == "flat"
    assert type(store._index).__name__ == "FlatIndex"


def test_auto_switches_to_e8ivf_at_threshold(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 50)
    store = MyceliumKV(8, index="auto", auto_flush=False)
    data = _data(60)
    store.put_many(_keys(len(data)), data)
    hits = store.nearest(data[0], k=3)
    assert store.index_name == "e8ivf"
    assert type(store._index).__name__ == "E8IVFPQIndex"
    assert hits[0].key == "k0"


def test_auto_uses_d4_ivf_for_4_aligned_dimensions(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 20)
    store = MyceliumKV(4, index="auto", auto_flush=False)
    data = _data(40, dim=4)
    store.put_many(_keys(len(data)), data)
    store.nearest(data[0], k=3)
    assert store.index_name == "ivf"
    assert type(store._index).__name__ == "D4IVFPQIndex"


def test_auto_stays_flat_for_non_aligned_dimensions(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 10)
    store = MyceliumKV(6, index="auto", auto_flush=False)
    data = _data(30, dim=6)
    store.put_many(_keys(len(data)), data)
    store.nearest(data[0], k=3)
    assert store.index_name == "flat"


def test_flat_preserves_float32_without_a_float64_copy():
    store = MyceliumKV(8, index="flat", auto_flush=False)
    data = _data(20).astype(np.float32)
    store.put_many(_keys(len(data)), data)
    hits = store.nearest(data[0], k=3)
    assert hits[0].key == "k0"
    assert store._index._vectors[0].dtype == np.float32
    assert store._index._matrix.dtype == np.float32


def test_auto_single_put_crossing_threshold(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 20)
    store = MyceliumKV(8, index="auto", auto_flush=False)
    data = _data(20)
    for key, vector in zip(_keys(len(data)), data):
        store.put(key, vector)
    assert store.index_name == "flat"
    assert store._dirty is True
    store.nearest(data[0], k=3)
    assert store.index_name == "e8ivf"


def test_auto_resolved_index_survives_reload(tmp_path, monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 20)
    path = tmp_path / "auto.npz"
    store = MyceliumKV(8, index="auto", path=path, auto_flush=False)
    data = _data(40)
    store.put_many(_keys(len(data)), data)
    store.flush()
    reopened = MyceliumKV.load(path)
    assert reopened.index_name == "e8ivf"
    assert reopened.nearest(data[0], k=1)[0].key == "k0"
    assert type(reopened._index).__name__ == "E8IVFPQIndex"


def test_explicit_flat_is_not_auto_upgraded(monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 10)
    store = MyceliumKV(8, index="flat", auto_flush=False)
    data = _data(30)
    store.put_many(_keys(len(data)), data)
    store.nearest(data[0], k=3)
    assert store.index_name == "flat"


def test_auto_budget_explain_reports_resolved_index(tmp_path, monkeypatch):
    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 20)
    db = MyceliumDB.open(tmp_path / "budget.db", dim=8, index="auto")
    data = _data(40)
    db.put_many(_keys(len(data)), data)
    result = db.search_with_budget(data[0], k=3)
    assert result.explain.index == "e8ivf"
    db.close()


def test_new_store_defaults_to_auto():
    store = MyceliumKV(8, auto_flush=False)
    assert store.index_mode == "auto"
    assert store.index_name == "flat"


def test_auto_snapshot_keeps_a_resolved_index_field(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(kv, "AUTO_INDEX_THRESHOLD", 20)
    path = tmp_path / "compat.npz"
    store = MyceliumKV(8, index="auto", path=path, auto_flush=False)
    data = _data(40)
    store.put_many(_keys(len(data)), data)
    store.flush()
    with np.load(path) as snapshot:
        meta = json.loads(str(snapshot["meta"]))
    assert meta["index"] != "auto"
    assert meta["index_mode"] == "auto"
    assert meta["index_resolved"] in ("flat", "e8ivf")


def test_auto_profile_scales_lists_and_probes_with_count():
    store = MyceliumKV(8, index="auto", auto_flush=False)
    store._vectors = [None] * 1_000_000
    assert store._auto_index_kwargs() == {"nlist": 244, "nprobe": 23}
    store._vectors = [None] * 100_000
    assert store._auto_index_kwargs() == {"nlist": 24, "nprobe": 4}


def test_explicit_index_keeps_its_own_kwargs():
    store = MyceliumKV(8, index="e8ivf", nlist=32, nprobe=4, auto_flush=False)
    store._vectors = [None] * 1_000_000
    assert store._auto_index_kwargs() == {"nlist": 32, "nprobe": 4}


def test_auto_native_threads_scales_with_service_concurrency():
    from mycelium.service_defaults import auto_native_threads

    assert auto_native_threads(None, cpu_count=8) == 1
    assert auto_native_threads(4, cpu_count=8) == 2
    assert auto_native_threads(4, workers=2, cpu_count=8) == 1
    assert auto_native_threads(8, cpu_count=4) == 1
    assert auto_native_threads(1, cpu_count=8) is None
    assert auto_native_threads(2, cpu_count=0) == 1


def _service_fake(nlist=244, nprobe=23, candidates=300, name="e8ivf"):
    class Index:
        pass

    class Store:
        index_name = name

        def __init__(self):
            self._index = Index()
            self._index.nlist = nlist
            self._index.nprobe = nprobe
            self._index.candidates = candidates
            self.ensured = 0

        def _ensure_index(self):
            self.ensured += 1

    class DB:
        pass

    db = DB()
    db.store = Store()
    return db


def test_service_defaults_cap_ivf_probe_and_candidates():
    from mycelium.service_defaults import apply_index_defaults

    db = _service_fake()
    applied = apply_index_defaults(db, max_concurrent=4)
    assert applied == {"nprobe": 12, "candidates": 150}
    assert db.store._index.nprobe == 12
    assert db.store._index.candidates == 150

    db = _service_fake()
    apply_index_defaults(db, max_concurrent=None)
    assert db.store._index.nprobe == 12
    assert db.store._index.candidates == 150

    db = _service_fake()
    assert apply_index_defaults(db, max_concurrent=1) is None
    assert (db.store._index.nprobe, db.store._index.candidates) == (23, 300)

    db = _service_fake()
    assert apply_index_defaults(db, max_concurrent=4, service_defaults=False) is None
    assert (db.store._index.nprobe, db.store._index.candidates) == (23, 300)

    db = _service_fake()
    apply_index_defaults(db, max_concurrent=4, nprobe=7)
    assert (db.store._index.nprobe, db.store._index.candidates) == (7, 150)

    db = _service_fake()
    apply_index_defaults(db, max_concurrent=4, candidates=40)
    assert (db.store._index.nprobe, db.store._index.candidates) == (12, 40)

    db = _service_fake(nlist=32, nprobe=4, candidates=4)
    apply_index_defaults(db, max_concurrent=4)
    assert (db.store._index.nprobe, db.store._index.candidates) == (4, 4)

    db = _service_fake(name="flat")
    assert apply_index_defaults(db, max_concurrent=4) is None
    assert db.store.ensured == 0
