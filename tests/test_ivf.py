"""Tests for the IVF coarse quantizer."""

import numpy as np

from mycelium.store import D4IVFPQIndex, kmeans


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
    reloaded = D4IVFPQIndex(4, nlist=3, nprobe=3, candidates=len(data), affine=True)
    reloaded.load_state(state, state, data, [None] * len(data))
    assert len(reloaded) == len(data)
    for query in data[:10]:
        found, _ = reloaded.search(query, k=1)
        assert found == chunked.search(query, k=1)[0]
