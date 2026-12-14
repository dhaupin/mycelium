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
