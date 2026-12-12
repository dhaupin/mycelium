"""Scale regression gate pass/fail cases."""

import pytest

from experiments.scale_contract import ContractError
from experiments.scale_gate import compare


def _receipt(**overrides):
    data = {
        "schema": "mycelium-scale-run@1",
        "code_version": "test",
        "corpus": {
            "name": "synthetic-gaussian",
            "dim": 64,
            "count": 1_000_000,
            "synthetic": True,
            "seed": 7,
        },
        "lane": "flat.exact",
        "index": "flat",
        "hardware": {"cpu": "test", "cores": 4, "ram_gb": 16},
        "runtime": {"python": "3.12"},
        "metrics": {
            "recall_at_10": 1.0,
            "qps": 1000.0,
            "p50_ms": 1.0,
            "p95_ms": 2.0,
            "p99_ms": 3.0,
            "rss_mb": 1000.0,
            "build_s": 3600.0,
            "index_bytes": 100_000_000,
            "bytes_per_query": 500.0,
        },
        "config": {"k": 10, "queries": 10},
        "failures": [],
    }
    for key, value in overrides.items():
        if key in {"metrics", "corpus"}:
            data[key].update(value)
        else:
            data[key] = value
    return data


def test_gate_passes_identical():
    result = compare(_receipt(), _receipt())
    assert result["ok"] is True
    assert result["failures"] == []


def test_gate_rejects_recall_drop():
    result = compare(_receipt(), _receipt(metrics={"recall_at_10": 0.98}))
    assert result["ok"] is False
    assert any(failure["name"] == "recall_at_10" for failure in result["failures"])


def test_gate_rejects_byte_growth():
    result = compare(
        _receipt(),
        _receipt(metrics={"index_bytes": 120_000_000, "bytes_per_query": 600.0}),
    )
    assert result["ok"] is False
    assert {failure["name"] for failure in result["failures"]} >= {
        "bytes_per_vector",
        "bytes_per_query",
    }


def test_gate_rejects_latency_growth():
    result = compare(_receipt(), _receipt(metrics={"p50_ms": 2.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "p50_ms" for failure in result["failures"])


def test_gate_rejects_qps_drop():
    result = compare(_receipt(), _receipt(metrics={"qps": 700.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "qps" for failure in result["failures"])


def test_gate_rejects_rss_growth():
    result = compare(_receipt(), _receipt(metrics={"rss_mb": 2000.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "rss_mb" for failure in result["failures"])


def test_gate_skips_missing_bytes_per_query():
    result = compare(_receipt(), _receipt(metrics={"bytes_per_query": None}))
    assert result["ok"] is True
    check = next(
        check for check in result["checks"] if check["name"] == "bytes_per_query"
    )
    assert check["note"] == "skipped"


def test_gate_requires_same_corpus():
    with pytest.raises(ContractError, match="corpus.count mismatch"):
        compare(_receipt(), _receipt(corpus={"count": 2_000_000}))


def test_gate_requires_same_index():
    with pytest.raises(ContractError, match="index mismatch"):
        compare(_receipt(), _receipt(index="ivf"))
