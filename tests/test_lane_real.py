"""T39/T40: real-corpus lane evaluation and leaderboard integration."""

import numpy as np

from experiments.build_web import build_lanes
from experiments.lane_real import evaluate_spec
from mycelium.store.lane_spec import LaneSpec


def test_real_evaluator_reports_holdout_recall():
    rng = np.random.default_rng(39)
    centers = rng.normal(size=(6, 64))
    labels = rng.integers(0, 6, size=64)
    train = centers[labels] + 0.2 * rng.normal(size=(64, 64))
    queries = centers[rng.integers(0, 6, size=16)] + 0.2 * rng.normal(size=(16, 64))
    d4 = evaluate_spec(LaneSpec("d4", 64, 6), train, queries)
    e8 = evaluate_spec(LaneSpec("e8", 64, 6, 5), train, queries)
    assert d4["bytes_per_code"] == 48
    assert e8["bytes_per_code"] == 93
    assert 0.0 <= d4["recall_at_10"] <= 1.0
    assert 0.0 <= e8["recall_at_10"] <= 1.0
    assert e8["mse"] < d4["mse"]


def test_leaderboard_renders_the_real_holdout_section():
    page = build_lanes()
    assert "Real-corpus holdout" in page
    assert "20 Newsgroups LSA" in page
    assert "lane_real_report.json" in page
