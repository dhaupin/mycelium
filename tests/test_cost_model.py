"""Cost model normalization and schema checks."""

import pytest

from experiments.cost_model import build_cost_model, cost_row, markdown_table
from experiments.scale_contract import ContractError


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


def test_cost_row_normalizes_to_one_million():
    row = cost_row(
        "receipt.json", _receipt(), hourly_rate=0.10, storage_gb_month=0.02
    )
    assert row["bytes_per_vector"] == 100.0
    assert row["bytes_per_query"] == 500.0
    assert row["rss_per_million_mb"] == 1000.0
    assert row["build_s_per_million"] == 3600.0
    assert row["query_s_per_million"] == 1000.0
    assert row["cpu_cost_per_million_queries_usd"] == pytest.approx(
        1000.0 / 3600.0 * 0.10, abs=1e-6
    )
    assert row["build_cpu_cost_per_million_vectors_usd"] == pytest.approx(0.10)
    assert row["storage_cost_per_million_vectors_month_usd"] == pytest.approx(
        100_000_000 / 1e9 * 0.02
    )


def test_cost_model_schema_and_markdown():
    model = build_cost_model(
        [("receipt.json", _receipt())],
        hourly_rate=0.10,
        storage_gb_month=0.02,
    )
    assert model["schema"] == "mycelium-cost-model@1"
    assert model["rows"][0]["corpus"] == "synthetic-gaussian"
    table = markdown_table(model)
    assert "| Source | Corpus |" in table
    assert "receipt.json" in table


def test_cost_model_rejects_invalid_receipt():
    data = _receipt()
    del data["metrics"]["qps"]
    with pytest.raises(ContractError, match="metrics missing qps"):
        cost_row("bad.json", data, hourly_rate=0.10, storage_gb_month=0.02)
