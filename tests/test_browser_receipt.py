"""T44a: browser receipt structure and legacy compatibility."""

import json
from pathlib import Path

from experiments.browser_receipt import LEGACY_SCHEMA, SCHEMA, load, validate

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "labs/data"


def test_current_receipt_is_valid_but_not_verified():
    receipt, errors = load(DATA / "browser_receipt_example.json")
    assert not errors
    assert receipt["schema"] == SCHEMA
    assert receipt["runs"] == 5
    assert receipt["verification"] is False
    assert len(receipt["rows"]) == 2


def test_legacy_browser_export_normalizes_to_one_run():
    receipt, errors = load(DATA / "browser_receipt_legacy_example.json")
    assert not errors
    assert receipt["schema"] == LEGACY_SCHEMA
    assert receipt["runs"] == 1
    assert receipt["rows"][0]["runs"] == 1
    assert receipt["rows"][0]["pareto_runs"] == 1


def test_receipt_rejects_network_or_impossible_metrics():
    data = json.loads((DATA / "browser_receipt_example.json").read_text())
    data["network"] = True
    receipt, errors = validate(data)
    assert receipt["network"] is True
    assert "browser receipts must be local-only (network=false)" in errors

    data = json.loads((DATA / "browser_receipt_example.json").read_text())
    data["rows"][0]["recall_at_10"] = 1.1
    _, errors = validate(data)
    assert any("recall_at_10 must be 0..1" in error for error in errors)


def test_receipt_rejects_non_object_payload():
    receipt, errors = validate([])
    assert receipt == {}
    assert errors == ["receipt must be a JSON object"]


def test_receipt_accepts_device_calibration_and_rejects_bad_values():
    data = json.loads((DATA / "browser_receipt_example.json").read_text())
    data["calibration"] = {
        "kind": "float32-dot-64x1000",
        "ops": 1000,
        "dim": 64,
        "elapsed_ms": 2.5,
    }
    receipt, errors = validate(data)
    assert not errors
    assert receipt["calibration"]["elapsed_ms"] == 2.5

    data["calibration"]["elapsed_ms"] = 0
    receipt, errors = validate(data)
    assert receipt == {}
    assert any("calibration.elapsed_ms" in error for error in errors)
