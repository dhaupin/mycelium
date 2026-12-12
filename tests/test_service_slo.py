"""Concurrent HTTP service SLO harness tests."""

import pytest

from experiments.service_contract import validate_result
from experiments.service_slo import run_service_slo


def test_service_slo_measures_concurrent_http_levels(tmp_path):
    receipt = run_service_slo(
        count=200,
        dim=8,
        queries=8,
        k=5,
        concurrency=[1, 2],
        max_concurrent=2,
        warmup=1,
        seed=7,
        db_path=tmp_path / "slo.npz",
    )
    assert receipt["schema"] == "mycelium-service-slo@1"
    assert [level["concurrency"] for level in receipt["levels"]] == [1, 2]
    assert all(level["requests"] == 8 for level in receipt["levels"])
    assert all(level["errors"] == 0 for level in receipt["levels"])
    assert all(level["recall_at_k"] == 1.0 for level in receipt["levels"])
    validate_result(receipt)


def test_service_slo_rejects_duplicate_concurrency(tmp_path):
    with pytest.raises(ValueError, match="duplicates"):
        run_service_slo(
            count=10,
            dim=4,
            queries=2,
            k=2,
            concurrency=[1, 1],
            db_path=tmp_path / "duplicate.npz",
        )
