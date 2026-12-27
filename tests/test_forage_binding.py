"""Receipt binding and foray grid tests."""

from __future__ import annotations

import copy
import json

import pytest

from mycelium.colony import add_receipts, empty_colony
from mycelium.forage import (
    ForageError,
    digest,
    expand_units,
    load_foray,
    receipt_body,
    run_foray,
    shard_id,
    verify_foray,
)
from mycelium.lane_lab import build_profile


def _foray(**grid) -> dict:
    profile = build_profile("fixed-64")
    data = {
        "schema": "mycelium-foray@1",
        "foray": "binding-test",
        "project": "mycelium-db",
        "corpus": {"profile": "fixed-64", "hash": profile["hash"]},
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6],
            "residual_bits": [5],
            "block": [0],
            "fit": ["per-block-center-scale"],
            "search": ["flat"],
        },
    }
    data["grid"].update(grid)
    return data


def _run(tmp_path, data):
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(data))
    out = tmp_path / "out"
    run_foray(path, out, max_units=1)
    return path, out, next((out / "receipts").glob("*.json"))


def test_search_is_a_grid_axis_and_changes_the_shard(tmp_path):
    data = _foray(search=["flat", "exact"])
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(data))
    units = expand_units(load_foray(path))
    assert [unit["search"] for unit in units] == ["flat", "exact"]
    assert len({shard_id(unit, data) for unit in units}) == 2


def test_verify_refuses_a_rehashed_receipt_with_a_different_spec(tmp_path):
    _, out, path = _run(tmp_path, _foray())
    receipt = json.loads(path.read_text())
    receipt["spec"]["residual_bits"] = 0
    receipt["receipt_hash"] = digest(receipt_body(receipt))
    path.write_text(json.dumps(receipt))
    report = verify_foray(out)
    assert not report["valid"]
    assert "spec does not match" in report["errors"][0]


def test_verify_refuses_empty_metrics_and_forged_metadata(tmp_path):
    _, out, path = _run(tmp_path, _foray())
    original = json.loads(path.read_text())
    forged = copy.deepcopy(original)
    forged["metrics"] = {}
    forged["receipt_hash"] = digest(receipt_body(forged))
    path.write_text(json.dumps(forged))
    assert not verify_foray(out)["valid"]

    forged = copy.deepcopy(original)
    forged["pins"] = {"code": "other", "harness": "1"}
    forged["receipt_hash"] = digest(receipt_body(forged))
    path.write_text(json.dumps(forged))
    assert not verify_foray(out)["valid"]


def test_verify_refuses_a_receipt_published_under_a_different_foray(tmp_path):
    _, out, path = _run(tmp_path, _foray())
    receipt = json.loads(path.read_text())
    receipt["foray"] = "other-foray"
    receipt["receipt_hash"] = digest(receipt_body(receipt))
    path.write_text(json.dumps(receipt))
    assert not verify_foray(out)["valid"]


def test_colony_add_receipts_refuses_an_unbound_receipt(tmp_path):
    _, _, path = _run(tmp_path, _foray())
    receipt = json.loads(path.read_text())
    receipt["metrics"] = {"bytes_per_code": 198}
    receipt["receipt_hash"] = digest(receipt_body(receipt))
    with pytest.raises(ValueError):
        add_receipts(empty_colony(), [receipt])


def test_code_pin_mismatch_is_refused(tmp_path, monkeypatch):
    data = _foray()
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(data))
    monkeypatch.setenv("MYCELIUM_CODE_PIN", "different")
    with pytest.raises(ForageError, match="code pin"):
        run_foray(path, tmp_path / "out", max_units=1)

def _keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _keys(child)


def test_receipt_carries_no_user_data_or_credentials(tmp_path):
    _, _, path = _run(tmp_path, _foray())
    receipt = json.loads(path.read_text())
    forbidden = {
        "collection",
        "collection_name",
        "collections",
        "query",
        "queries",
        "vector",
        "vectors",
        "passphrase",
        "write_secret",
        "token",
        "signing_key",
        "private_key",
    }
    assert not set(_keys(receipt)) & forbidden
    text = json.dumps(receipt)
    assert "MYCELIUM_" not in text
    assert "GS1-" not in text
    assert "BEGIN " not in text

