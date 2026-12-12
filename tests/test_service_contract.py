"""Service SLO contract pass/fail cases."""

import pytest

from experiments.service_contract import ContractError, validate_result


def _level(concurrency=1, requests=2, errors=0):
    return {
        "concurrency": concurrency,
        "requests": requests,
        "errors": errors,
        "error_rate": errors / requests,
        "qps": 100.0,
        "success_qps": (requests - errors) / 0.02,
        "p50_ms": 1.0,
        "p95_ms": 2.0,
        "p99_ms": 3.0,
        "max_ms": 4.0,
        "recall_at_k": 1.0,
        "bytes_per_query": 100.0,
        "status_counts": {"200": requests - errors, **({"503": errors} if errors else {})},
        "wall_s": 0.02,
    }


def _receipt():
    return {
        "schema": "mycelium-service-slo@1",
        "code_version": "test",
        "corpus": {"name": "synthetic-gaussian", "dim": 8, "count": 200},
        "server": {
            "host": "127.0.0.1",
            "table": "documents",
            "index": "flat",
            "readonly": False,
            "max_concurrent": 2,
        },
        "config": {
            "k": 10,
            "queries": 2,
            "warmup": 0,
            "concurrency": [1, 2],
        },
        "hardware": {"cpu": "test", "cores": 4, "ram_gb": 16},
        "runtime": {"python": "3.12"},
        "levels": [_level(1), _level(2)],
        "failures": [],
    }


def test_service_contract_accepts_valid_receipt():
    assert validate_result(_receipt())["schema"] == "mycelium-service-slo@1"


def test_service_contract_rejects_missing_level_metric():
    data = _receipt()
    del data["levels"][0]["p99_ms"]
    with pytest.raises(ContractError, match="missing p99_ms"):
        validate_result(data)


def test_service_contract_rejects_bad_percentiles():
    data = _receipt()
    data["levels"][0]["p50_ms"] = 5.0
    with pytest.raises(ContractError, match="latency percentiles"):
        validate_result(data)


def test_service_contract_rejects_status_count_mismatch():
    data = _receipt()
    data["levels"][0]["status_counts"] = {"200": 1}
    with pytest.raises(ContractError, match="sum to requests"):
        validate_result(data)


def test_service_contract_rejects_uncovered_concurrency():
    data = _receipt()
    data["config"]["concurrency"] = [1, 2, 4]
    with pytest.raises(ContractError, match="cover config.concurrency"):
        validate_result(data)


def test_service_contract_rejects_bad_error_rate():
    data = _receipt()
    data["levels"][0]["error_rate"] = 1.5
    with pytest.raises(ContractError, match="error_rate"):
        validate_result(data)
