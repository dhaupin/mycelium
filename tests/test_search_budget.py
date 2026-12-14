import numpy as np
import pytest

from mycelium import MyceliumDB, SearchBudget


def _db(tmp_path, compact=True, count=40):
    db = MyceliumDB.open(
        tmp_path / "budget.npz", dim=8, compact=compact, auto_flush=False
    )
    rng = np.random.default_rng(7)
    for index in range(count):
        db.put(f"k{index:02d}", rng.normal(size=8), {"bucket": index % 3})
    db.flush()
    return db


def test_exact_search_reports_candidates_bytes_and_recall(tmp_path):
    db = _db(tmp_path)
    try:
        result = db.search_with_budget(
            np.ones(8), k=4, budget={"recall_target": 1.0}
        )
        explain = result.explain.to_dict()
        assert len(result.matches) == 4
        assert explain["index"] == "flat"
        assert explain["source"] == "vectors"
        assert explain["candidates"] == 40
        assert explain["bytes_read"] == 40 * 8 * 8
        assert explain["estimated_recall"] == 1.0
        assert explain["recall_target_met"] is True
        assert explain["budget_met"] is True
        assert explain["fallback"] is None
        assert explain["latency_ms"] >= 0
    finally:
        db.close()


def test_byte_and_latency_budgets_are_reported_honestly(tmp_path):
    db = _db(tmp_path)
    try:
        too_small = db.search_with_budget(
            np.ones(8), k=3, budget={"bytes_budget": 8}
        )
        assert too_small.explain.budget_met is False
        assert too_small.explain.fallback == "bytes_budget_exceeded"

        no_latency = db.search_with_budget(
            np.ones(8), k=3, budget={"latency_budget_ms": 0}
        )
        assert no_latency.explain.budget_met is False
        assert no_latency.explain.fallback == "latency_budget_exceeded"
    finally:
        db.close()


def test_candidate_budget_fails_closed_on_flat(tmp_path):
    db = _db(tmp_path)
    try:
        result = db.search_with_budget(
            np.ones(8), k=3, budget={"max_candidates": 2}
        )
        assert result.explain.candidates == 40
        assert result.explain.fallback == "candidates_not_supported"
        assert result.explain.budget_met is False
    finally:
        db.close()


def test_where_filter_reduces_reported_candidates(tmp_path):
    db = _db(tmp_path)
    try:
        result = db.search_with_budget(
            np.ones(8), k=3, where={"bucket": 1}
        )
        assert result.explain.candidates == 13
        assert result.explain.bytes_read == 13 * 8 * 8
        assert all(match.payload["bucket"] == 1 for match in result.matches)
    finally:
        db.close()


@pytest.mark.parametrize("field", ["recall_target", "latency_budget_ms"])
def test_budget_rejects_overflowing_numbers(field):
    with pytest.raises(ValueError):
        SearchBudget.from_dict({field: 10**400})


def test_codes_source_reports_code_bytes(tmp_path):
    db = _db(tmp_path)
    db.close()
    with MyceliumDB.open(tmp_path / "budget.npz", readonly=True) as reader:
        result = reader.search_with_budget(np.ones(8), k=3, budget={"source": "codes"})
        assert result.explain.source == "codes"
        assert result.explain.bytes_read == 40 * reader.store._codec.nbytes
        assert result.explain.estimated_recall is None
        assert result.explain.recall_target_met is None


def test_budget_validation():
    assert SearchBudget.from_dict({"bytes_budget": 10}).bytes_budget == 10
    with pytest.raises(ValueError, match="between 0 and 1"):
        SearchBudget(recall_target=2)
    with pytest.raises(ValueError, match="must not be negative"):
        SearchBudget(bytes_budget=-1)
    with pytest.raises(ValueError, match="finite"):
        SearchBudget(latency_budget_ms=float("nan"))
    with pytest.raises(ValueError, match="unknown"):
        SearchBudget.from_dict({"nope": 1})
