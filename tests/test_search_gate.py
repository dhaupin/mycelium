import json

import pytest

from experiments.search_gate import GateError, compare, load_receipt


def receipt(**chosen):
    return {
        "schema": "mycelium-search-perf@1",
        "corpus": {"name": "synthetic", "dim": 16, "count": 1000},
        "chosen": {
            "plan": {"kind": "flat"},
            "recall_at_10": 0.99,
            "p50_ms": 1.0,
            "p95_ms": 1.2,
            "p99_ms": 1.5,
            "qps": 100.0,
            "bytes_per_query": 1000.0,
            **chosen,
        },
    }


def test_compare_passes_within_thresholds():
    result = compare(receipt(), receipt(p99_ms=2.0, qps=60.0))
    assert result["ok"] is True
    assert result["failures"] == []


def test_compare_reports_recall_latency_qps_and_bytes():
    result = compare(
        receipt(),
        receipt(recall_at_10=0.90, p99_ms=4.0, qps=20.0, bytes_per_query=2000.0),
    )
    assert result["ok"] is False
    assert {item["name"] for item in result["failures"]} == {
        "recall_at_10",
        "p99_ms",
        "qps",
        "bytes_per_query",
    }


def test_compare_reports_a_plan_change_but_passes_by_default():
    result = compare(
        receipt(),
        receipt(plan={"kind": "adaptive", "nprobe": 2, "candidates": 150}),
    )
    assert result["ok"] is True
    assert result["plan_changed"] is True
    assert {item["name"] for item in result["failures"]} == set()


def test_compare_can_require_the_same_plan():
    result = compare(
        receipt(),
        receipt(plan={"kind": "adaptive", "nprobe": 2, "candidates": 150}),
        require_same_plan=True,
    )
    assert result["ok"] is False
    assert result["plan_changed"] is True
    assert [item["name"] for item in result["failures"]] == ["same_plan"]
    same = compare(receipt(), receipt(), require_same_plan=True)
    assert same["ok"] is True
    assert same["plan_changed"] is False


def test_compare_rejects_corpus_mismatch():
    other = receipt()
    other["corpus"]["count"] = 2000
    with pytest.raises(GateError, match="corpus.count"):
        compare(receipt(), other)


def test_load_receipt_validates_schema_and_fields(tmp_path):
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt()), encoding="utf-8")
    assert load_receipt(path)["chosen"]["qps"] == 100.0
    broken = receipt()
    broken["schema"] = "other"
    path.write_text(json.dumps(broken), encoding="utf-8")
    with pytest.raises(GateError, match="schema"):
        load_receipt(path)
