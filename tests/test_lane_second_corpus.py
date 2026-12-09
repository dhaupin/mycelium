"""T42b second-corpus harness guards."""

import pytest

pytest.importorskip("sklearn")

from experiments.lane_second_corpus import (
    load_digits_corpus,
    split,
    summary,
)


def test_split_is_disjoint_and_sized():
    embeddings, meta = load_digits_corpus()
    assert meta["source"] == "sklearn-digits"
    assert embeddings.shape == (1797, 64)
    train, queries = split(embeddings, 1197, 600, seed=7)
    assert train.shape == (1197, 64)
    assert queries.shape == (600, 64)
    assert not any(
        (row == queries).all() for row in train
    )


def test_summary_reports_proposal_delta():
    lane = "e8.v1.d64.b8.q6.r5"
    rows = [
        {
            "seed": seed,
            "lane_id": lane,
            "metrics": {
                "bytes_per_code": 93,
                "mse": 0.01,
                "recall_at_10": 0.9,
                "search_ms": 1.0,
            },
        }
        for seed in (7, 11, 23)
    ]
    result = summary(rows)
    assert result["default"]["runs"] == 3
    assert result["default"]["mean"]["recall_at_10"] == 0.9
