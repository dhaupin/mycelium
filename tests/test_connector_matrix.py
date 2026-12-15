"""The committed connector matrix must match the registries."""

from __future__ import annotations

from experiments.connector_matrix import OUT, build, main


def test_matrix_receipt_is_current():
    assert main(["--check"]) == 0


def test_matrix_counts_and_evidence():
    payload = build()
    assert payload["counts"] == {
        "connectors": 4,
        "adapters": 3,
        "supported": 6,
        "not_supported": 6,
    }
    assert {pair["connector_family"] for pair in payload["pairs"]} == {
        "http",
        "sql",
    }
    assert {pair["adapter_family"] for pair in payload["pairs"]} == {"sql"}
    for pair in payload["pairs"]:
        if pair["status"] == "supported":
            assert pair["evidence"], pair
        else:
            assert pair["evidence"] == []
    assert OUT.exists()
