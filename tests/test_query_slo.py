"""S4 query-service SLO harness tests."""

from __future__ import annotations


import numpy as np

from experiments.query_slo import evaluate_budget, latency_summary, percentile, run_load
from mycelium.db import MyceliumDB
from mycelium_ext.connectors.http_api import HttpApiServer


def test_percentile_handles_edges():
    assert percentile([], 0.99) == 0.0
    assert percentile([5.0], 0.99) == 5.0
    assert percentile([1.0, 2.0, 3.0], 0.50) == 2.0
    assert percentile([1.0, 2.0, 3.0], 0.95) == 2.9


def test_latency_summary():
    summary = latency_summary([1.0, 2.0, 3.0, 4.0])
    assert summary["count"] == 4
    assert summary["p50"] == 2.5
    assert summary["p99"] > summary["p95"] > summary["p50"]
    assert summary["max"] == 4.0


def test_budget_failures_are_typed():
    result = {
        "latency_ms": {"p99": 25.0},
        "qps": 10.0,
        "errors": {"rate": 0.01},
    }
    passed, failures = evaluate_budget(
        result, {"p99_ms": 20, "min_qps": 20, "max_error_rate": 0.001}
    )
    assert passed is False
    assert len(failures) == 3
    passed, failures = evaluate_budget(result, None)
    assert passed is True
    assert failures == []


def test_concurrent_http_search(tmp_path):
    path = tmp_path / "slo.db"
    rng = np.random.default_rng(4)
    vectors = rng.normal(size=(200, 32))
    with MyceliumDB(path, dim=32) as db:
        db.put_many([str(index) for index in range(200)], vectors.tolist())
        db.flush()

    db = MyceliumDB(path, readonly=True)
    server = HttpApiServer(db, port=0)
    try:
        server.start()
        queries = rng.normal(size=(7, 32)).tolist()
        result = run_load(
            port=server.port,
            collection="documents",
            queries=queries,
            requests=12,
            concurrency=3,
            k=5,
            warmup=2,
        )
    finally:
        server.stop()
        db.close()

    assert result["requests"] == 12
    assert result["errors"]["count"] == 0
    assert result["latency_ms"]["count"] == 12
    assert result["matches"] == [5]
    assert result["qps"] > 0
