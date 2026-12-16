"""Tests for the IVF coarse quantizer."""

import numpy as np
import pytest

from mycelium.store import D4IVFPQIndex, E8IVFPQIndex, kmeans, native
from mycelium.store import ivf as ivf_module


def _blobs(seed=0, n=300):
    rng = np.random.default_rng(seed)
    centers = np.array(
        [[0.0, 0.0, 0.0, 0.0], [8.0, 0.0, 0.0, 0.0], [0.0, 8.0, 0.0, 0.0]]
    )
    data = np.vstack([center + rng.normal(0, 0.3, (n, 4)) for center in centers])
    return data, centers


def test_kmeans_finds_blob_centers():
    data, centers = _blobs()
    found = kmeans(data, 3, seed=0)
    for center in centers:
        assert np.min(np.linalg.norm(found - center, axis=1)) < 0.2


def test_ivf_exact_with_all_cells_and_full_candidates():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=1, candidates=50, affine=True)
    index.fit(data).add(data)
    for query in data[:10]:
        truth = int(np.argmin(np.sum((data - query) ** 2, axis=1)))
        found, _ = index.search(query, k=1, nprobe=3, candidates=len(data))
        assert found[0] == truth


def test_ivf_one_probe_recall_on_separated_blobs():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=1, candidates=50, affine=True)
    index.fit(data).add(data)
    hits = 0
    for query in data[:30]:
        truth = set(np.argsort(np.sum((data - query) ** 2, axis=1))[:10].tolist())
        found, _ = index.search(query, k=10, nprobe=1, candidates=50)
        hits += len(truth & set(found))
    assert hits / 300 > 0.9


def test_ivf_scan_count_grows_with_nprobe():
    rng = np.random.default_rng(1)
    data = rng.normal(0, 1, (400, 8))
    index = D4IVFPQIndex(8, nlist=8, nprobe=1, candidates=50, affine=True)
    index.fit(data).add(data)
    index.search(data[0], k=10, nprobe=1, candidates=50)
    one = index.last_scanned
    index.search(data[0], k=10, nprobe=8, candidates=50)
    all_cells = index.last_scanned
    assert 0 < one < all_cells <= len(data)


def test_ivf_residual_codes_vary_within_one_cell():
    rng = np.random.default_rng(2)
    data = rng.normal(0, 0.01, (200, 4))
    index = D4IVFPQIndex(4, nlist=1, nprobe=1, candidates=200, affine=True)
    index.fit(data).add(data)
    assert len({tuple(code) for code in index.code_rows()}) > 1


def test_ivf_search_reports_scan_and_rerank_timing():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=1, candidates=50, affine=True)
    index.fit(data).add(data)
    index.search(data[0], k=10)
    assert set(index.last_timing) == {"scan_ms", "rerank_ms", "total_ms"}
    assert index.last_timing["total_ms"] >= index.last_timing["scan_ms"]


def test_ivf_cell_cache_is_invalidated_by_add():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    index.fit(data).add(data[:150])
    index.search(data[0], k=1)
    index.add(data[150:])

    truth = int(np.argmin(np.sum((data - data[0]) ** 2, axis=1)))
    found, _ = index.search(data[0], k=1)
    assert len(index) == len(data)
    assert index.last_scanned == len(data)
    assert found[0] == truth


def test_ivf_chunked_add_matches_one_shot_and_reloads():
    data, _ = _blobs()
    chunked = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    chunked.fit(data)
    chunked.add(data[:150])
    chunked.add(data[150:])
    one_shot = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    one_shot.fit(data).add(data)

    assert len(chunked) == len(data)
    for query in data[:10]:
        found_chunked, _ = chunked.search(query, k=1)
        found_one_shot, _ = one_shot.search(query, k=1)
        assert found_chunked == found_one_shot

    state = chunked.state_dict()
    assert state["list_offsets"][0] == 0
    assert state["list_offsets"][-1] == len(data)
    assert len(set(state["list_ids"].tolist())) == len(data)
    reloaded = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    reloaded.load_state(state, state, data, [None] * len(data))
    assert len(reloaded) == len(data)
    assert np.array_equal(reloaded._list_offsets, state["list_offsets"])
    assert np.array_equal(reloaded._list_ids, state["list_ids"])
    for query in data[:10]:
        found, _ = reloaded.search(query, k=1)
        assert found == chunked.search(query, k=1)[0]


def test_ivf_damaged_csr_falls_back_to_labels():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    index.fit(data).add(data)
    state = index.state_dict()
    damaged = dict(state)
    damaged["list_offsets"] = np.zeros(len(data) + 1, dtype=np.int64)
    reloaded = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    reloaded.load_state(damaged, damaged, data, [None] * len(data))
    assert reloaded._list_offsets is None
    found, _ = reloaded.search(data[0], k=1)
    truth = int(np.argmin(np.sum((data - data[0]) ** 2, axis=1)))
    assert found[0] == truth


@pytest.mark.skipif(
    not native.supports_i8_subset(), reason="native int8 subset scan not built"
)
def test_ivf_q8_candidate_scan_matches_float32_rerank():
    rng = np.random.default_rng(21)
    data = rng.normal(size=(5000, 8))
    index = D4IVFPQIndex(8, nlist=8, nprobe=4, candidates=100, affine=True)
    index.fit(data).add(data)
    query = data[7]
    found_q8, _ = index.search(query, k=10)
    assert index._decoded_q8 is not None
    assert index._decoded_q8.dtype == np.int8
    index._decoded_q8 = None
    index._decoded_scale = None
    found_f32, _ = index.search(query, k=10)
    assert found_q8 == found_f32


@pytest.mark.skipif(
    not native.supports_i8_subset(), reason="native int8 subset scan not built"
)
def test_ivf_warm_builds_q8_and_is_idempotent():
    rng = np.random.default_rng(22)
    data = rng.normal(size=(4200, 8))
    index = D4IVFPQIndex(8, nlist=4, nprobe=2, candidates=50, affine=True)
    index.fit(data).add(data)
    index.warm()
    q8 = index._decoded_q8
    assert q8 is not None
    index.warm()
    assert index._decoded_q8 is q8


@pytest.mark.skipif(
    not native.supports_i8_subset(), reason="native int8 subset scan not built"
)
def test_ivf_state_round_trips_persisted_q8_scan():
    rng = np.random.default_rng(24)
    data = rng.normal(size=(4200, 8))
    index = D4IVFPQIndex(8, nlist=4, nprobe=4, candidates=200, affine=True)
    index.fit(data).add(data)
    index.warm()
    expected, _ = index.search(data[7], k=10)
    state = index.state_dict()
    assert state["q8"].dtype == np.int8
    assert state["q8_scale"].shape == (8,)
    reloaded = D4IVFPQIndex(8, nlist=4, nprobe=4, candidates=200, affine=True)
    reloaded.load_state(state, state, data, [None] * len(data))
    assert reloaded._decoded_q8 is not None
    assert reloaded._decoded_chunks == []
    found, _ = reloaded.search(data[7], k=10)
    assert found == expected


@pytest.mark.skipif(
    not native.supports_i8_subset(), reason="native int8 subset scan not built"
)
def test_ivf_q8_release_rebuilds_before_add():
    rng = np.random.default_rng(23)
    data = rng.normal(size=(4200, 8))
    index = D4IVFPQIndex(8, nlist=4, nprobe=4, candidates=len(data), affine=True)
    index.fit(data).add(data)
    index.search(data[0], k=5)
    assert index._decoded_q8 is not None
    assert index._decoded_chunks == []
    index.add(data[:100])
    truth = int(np.argmin(np.sum((data - data[0]) ** 2, axis=1)))
    found, _ = index.search(data[0], k=1)
    assert len(index) == len(data) + 100
    assert found[0] == truth
    assert index._decoded_chunks == []


def test_add_matrix_can_defer_vector_storage_to_the_caller():
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    index.fit(data)
    index.add_matrix(data[:150], keep_vectors=False)
    index.add_matrix(data[150:], keep_vectors=False)
    assert index._vector_chunks == []

    index.set_vector_rows(list(data))
    assert index._vector_chunks == []
    truth = int(np.argmin(np.sum((data - data[0]) ** 2, axis=1)))
    found, _ = index.search(data[0], k=1)
    assert found[0] == truth


def test_adaptive_nprobe_expands_and_batch_matches_single():
    data = np.random.default_rng(11).normal(size=(2000, 8))
    index = E8IVFPQIndex(
        8,
        nlist=16,
        nprobe=2,
        candidates=50,
        adaptive_nprobe=10.0,
        adaptive_extra=2,
    )
    index.fit(data).add(data)
    query = data[7]
    index.search(query, k=5)
    adaptive_scanned = index.last_scanned
    index.search(query, k=5, nprobe=2)
    fixed_scanned = index.last_scanned
    assert adaptive_scanned >= fixed_scanned
    batch = index.search_batch([query, data[8]], k=5, nprobe=2)
    single = [index.search(query, k=5, nprobe=2), index.search(data[8], k=5, nprobe=2)]
    assert batch == single


def test_ivf_range_scan_matches_gather_path(monkeypatch):
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=50, affine=True)
    index.fit(data).add(data)
    query = data[0]
    monkeypatch.setattr(ivf_module, "RANGE_SCAN_MIN_ROWS", 10**9)
    exact = index.search(query, k=10)
    monkeypatch.setattr(ivf_module, "RANGE_SCAN_MIN_ROWS", 0)
    ranged = index.search(query, k=10)
    assert ranged == exact
    assert index._decoded_norms is not None


def test_ivf_range_scan_rebuilds_norms_after_add(monkeypatch):
    data, _ = _blobs()
    index = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=50, affine=True)
    index.fit(data).add(data[:150])
    monkeypatch.setattr(ivf_module, "RANGE_SCAN_MIN_ROWS", 0)
    index.search(data[0], k=10)
    assert index._decoded_norms is not None
    index.add(data[150:])
    assert index._decoded_norms is None
    truth = int(np.argmin(np.sum((data - data[0]) ** 2, axis=1)))
    found, _ = index.search(data[0], k=1)
    assert found[0] == truth
