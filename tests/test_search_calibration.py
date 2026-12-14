import json

import numpy as np
import pytest

from mycelium import MyceliumDB, SearchCalibration, SearchPlan


def _receipt(rows=None, *, index="e8ivf", dim=8):
    if rows is None:
        rows = [
            _row(1, 20, 0.80, 0.10, 0.20, 1000),
            _row(2, 50, 0.95, 0.20, 0.40, 500),
            _row(4, 100, 0.99, 0.50, 1.00, 200),
        ]
    return {
        "schema": "mycelium-search-perf@1",
        "index": index,
        "lane": "e8ivf.compact",
        "corpus": {"name": "fixture", "dim": dim, "count": 100},
        "rows": rows,
    }


def _row(nprobe, candidates, recall, p50, p99, qps, kind="fixed"):
    return {
        "plan": {
            "kind": kind,
            "nprobe": nprobe,
            "candidates": candidates,
            "adaptive_nprobe": 1.5 if kind == "adaptive" else None,
            "adaptive_extra": 2 if kind == "adaptive" else 0,
        },
        "recall_at_10": recall,
        "p50_ms": p50,
        "p99_ms": p99,
        "qps": qps,
    }


def _db(tmp_path):
    db = MyceliumDB(
        tmp_path / "calibration.npz",
        dim=8,
        index="e8ivf",
        compact=True,
        nlist=4,
        nprobe=1,
        candidates=20,
        auto_flush=False,
        fsync=False,
        persist_index=False,
    )
    rng = np.random.default_rng(3)
    db.put_many([str(index) for index in range(100)], rng.normal(size=(100, 8)))
    db.flush()
    db.warm_index()
    return db


def test_choose_prefers_lowest_p99_meeting_the_request():
    calibration = SearchCalibration.from_receipt(_receipt())

    chosen = calibration.choose(recall_target=0.9, p99_budget_ms=1.0)

    assert chosen is not None
    assert chosen.nprobe == 2
    assert chosen.candidates == 50
    assert chosen.recall_at_10 == 0.95


def test_choose_ignores_adaptive_rows_and_reports_no_plan():
    rows = [
        _row(2, 50, 0.99, 0.2, 0.4, 500, kind="adaptive"),
        _row(4, 100, 0.80, 0.5, 1.0, 200),
    ]
    calibration = SearchCalibration.from_receipt(_receipt(rows))

    assert calibration.choose(recall_target=0.95) is None
    assert calibration.choose(recall_target=0.7).nprobe == 4


def test_from_receipt_accepts_a_path_and_validates_identity(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(_receipt()), encoding="utf-8")
    calibration = SearchCalibration.from_receipt(path)

    assert calibration.index == "e8ivf"
    assert calibration.dim == 8
    calibration.validate_for("e8ivf", 8)
    with pytest.raises(ValueError, match="index"):
        calibration.validate_for("ivf", 8)
    with pytest.raises(ValueError, match="dimension"):
        calibration.validate_for("e8ivf", 16)


def test_bad_receipts_fail_closed():
    with pytest.raises(ValueError, match="schema"):
        SearchCalibration.from_receipt({"schema": "other", "rows": []})
    with pytest.raises(ValueError, match="no rows"):
        SearchCalibration.from_receipt({"schema": "mycelium-search-perf@1"})
    with pytest.raises(TypeError, match="path or object"):
        SearchCalibration.from_receipt([])
    with pytest.raises(ValueError, match="recall"):
        SearchPlan(nprobe=1, candidates=10, recall_at_10=1.5, p50_ms=0, p99_ms=0, qps=1)
    with pytest.raises(ValueError, match="finite"):
        SearchCalibration.from_receipt(_receipt()).choose(p99_budget_ms=float("nan"))


def test_non_object_receipt_file_fails_closed(tmp_path):
    path = tmp_path / "calibration.json"
    path.write_text("[]", encoding="utf-8")

    with pytest.raises(ValueError, match="must be an object"):
        SearchCalibration.from_receipt(path)


def test_search_with_budget_uses_calibration_plan(tmp_path):
    db = _db(tmp_path)
    calibration = SearchCalibration.from_receipt(_receipt())
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            budget={"recall_target": 0.9, "latency_budget_ms": 100},
            calibration=calibration,
        )
        explain = result.explain.to_dict()

        assert explain["index"] == "e8ivf"
        assert explain["nprobe"] == 2
        assert explain["candidates"] == 50
        assert explain["estimated_recall"] == 0.95
        assert explain["recall_target_met"] is True
        assert explain["budget_met"] is True
        assert explain["fallback"] is None
    finally:
        db.close()


def test_search_with_budget_accepts_a_receipt_path(tmp_path):
    db = _db(tmp_path)
    path = tmp_path / "calibration.json"
    path.write_text(json.dumps(_receipt()), encoding="utf-8")
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            budget={"recall_target": 0.9},
            calibration=path,
        )
        assert result.explain.nprobe == 2
        assert result.explain.candidates == 50
    finally:
        db.close()


def test_calibration_without_recall_selects_the_fastest_measured_plan(tmp_path):
    db = _db(tmp_path)
    calibration = SearchCalibration.from_receipt(_receipt())
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            calibration=calibration,
        )

        assert result.explain.nprobe == 1
        assert result.explain.candidates == 20
        assert result.explain.estimated_recall == 0.80
        assert result.explain.fallback is None
    finally:
        db.close()


def test_search_with_budget_fails_closed_when_calibration_has_no_plan(tmp_path):
    db = _db(tmp_path)
    calibration = SearchCalibration.from_receipt(_receipt())
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            budget={"recall_target": 0.999},
            calibration=calibration,
        )

        assert result.explain.estimated_recall is None
        assert result.explain.recall_target_met is None
        assert result.explain.budget_met is False
        assert result.explain.fallback == "calibration_no_plan"
    finally:
        db.close()


def test_calibration_no_plan_survives_a_byte_reduction(tmp_path):
    db = _db(tmp_path)
    calibration = SearchCalibration.from_receipt(_receipt())
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            budget={"recall_target": 0.999, "bytes_budget": 3200},
            calibration=calibration,
        )

        assert result.explain.fallback == "calibration_no_plan"
        assert result.explain.budget_met is False
    finally:
        db.close()


def test_explicit_budget_pin_wins_over_calibration(tmp_path):
    db = _db(tmp_path)
    calibration = SearchCalibration.from_receipt(_receipt())
    try:
        result = db.search_with_budget(
            np.ones(8),
            k=3,
            budget={"recall_target": 0.9, "nprobe": 1},
            calibration=calibration,
        )

        assert result.explain.nprobe == 1
        assert result.explain.estimated_recall is None
    finally:
        db.close()
