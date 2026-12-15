import numpy as np

from mycelium.store import l2


def test_python_topk_matches_distance_then_index_order(monkeypatch):
    monkeypatch.setattr(l2._native, "nearest_l2", lambda *args: None)
    matrix = np.array([[0.0, 0.0], [0.0, 0.0], [1.0, 0.0], [0.5, 0.0]])

    ids, distances = l2.nearest(matrix, [0.0, 0.0], 3)

    assert ids == [0, 1, 3]
    assert distances == [0.0, 0.0, 0.25]


def test_python_topk_handles_more_requests_than_rows(monkeypatch):
    monkeypatch.setattr(l2._native, "nearest_l2", lambda *args: None)

    ids, distances = l2.nearest([[1.0, 0.0], [0.0, 1.0]], [0.0, 0.0], 5)

    assert ids == [0, 1]
    assert distances == [1.0, 1.0]


def test_range_scan_matches_gather_scan(monkeypatch):
    monkeypatch.setattr(l2._native, "nearest_l2", lambda *args: None)
    monkeypatch.setattr(l2._native, "nearest_l2_subset", lambda *args: None)
    rng = np.random.default_rng(5)
    matrix = rng.normal(size=(40, 6)).astype(np.float32)
    ranges = [(0, 7), (7, 13), (20, 25), (25, 40)]
    query = rng.normal(size=6)
    wanted = np.concatenate([np.arange(start, end) for start, end in ranges])
    expected, _ = l2.nearest_subset_arrays(matrix, wanted, query, 10)
    positions, _ = l2.nearest_ranges_arrays(matrix, ranges, query, 10)
    assert wanted[expected].tolist() == wanted[positions].tolist()
