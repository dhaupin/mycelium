"""Tests for pure colony merge rules."""

from __future__ import annotations

import json

import pytest

from mycelium.colony import (
    ColonyError,
    add_device,
    add_receipts,
    empty_colony,
    load_receipts,
    merge,
)
from mycelium.forage import (
    DETERMINISTIC_METRICS,
    RECEIPT_SCHEMA,
    digest,
    run_foray,
    shard_id,
)
from mycelium.store.lane_spec import LaneSpec


def _claim(device: str, expires: str) -> dict:
    return {"shard": "s1", "device": device, "expires": expires}


def test_claims_are_last_write_wins_by_expiry():
    left = {**empty_colony(), "claims": {"s1": _claim("a", "2026-01-01T00:00:00Z")}}
    right = {**empty_colony(), "claims": {"s1": _claim("b", "2026-01-01T00:05:00Z")}}
    assert merge(left, right)["claims"]["s1"]["device"] == "b"
    assert merge(right, left)["claims"]["s1"]["device"] == "b"


def test_devices_merge_on_last_seen():
    left = add_device(empty_colony(), device_id="a", name="old", now="2026-01-01T00:00:00Z")
    right = add_device(left, device_id="a", name="new", now="2026-01-01T00:01:00Z")
    merged = merge(left, right)
    assert merged["devices"]["a"]["name"] == "new"


def _receipt():
    foray = {
        "foray": "unit-test",
        "corpus": {"profile": "fixed-64", "hash": "00" * 32},
        "pins": {"code": "test", "harness": "1"},
    }
    unit = {
        "kernel": "e8",
        "dim": 64,
        "base_bits": 6,
        "residual_bits": 5,
        "block": 0,
        "fit": "per-block-center-scale",
        "packing": "little-endian-contiguous",
    }
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "shard": shard_id(unit, foray),
        "foray": foray["foray"],
        "unit": unit,
        "spec": LaneSpec(
            kernel="e8", dim=64, base_bits=6, residual_bits=5, block=0
        ).to_dict(),
        "corpus": foray["corpus"],
        "pins": foray["pins"],
        "metrics": {key: 0 for key in DETERMINISTIC_METRICS},
    }
    receipt["receipt_hash"] = digest(receipt)
    return receipt


def test_receipts_are_a_union_and_bad_hashes_are_refused():
    receipt = _receipt()
    state = add_receipts(empty_colony(), [receipt])
    assert receipt["receipt_hash"] in state["receipts"]
    same = merge(state, add_receipts(empty_colony(), [receipt]))
    assert len(same["receipts"]) == 1

    broken = dict(receipt)
    broken["metrics"] = {"bytes_per_code": 1}
    with pytest.raises(ColonyError):
        add_receipts(empty_colony(), [broken])


def test_wrong_schema_is_refused():
    with pytest.raises(ColonyError):
        merge({"schema": "other"}, empty_colony())


def test_load_receipts_reads_the_receipts_subdirectory(tmp_path):
    foray = {
        "schema": "mycelium-foray@1",
        "foray": "load-test",
        "project": "mycelium-db",
        "corpus": {
            "profile": "fixed-64",
            "hash": "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1",
        },
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6],
            "residual_bits": [5],
        },
    }
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(foray))
    out = tmp_path / "out"
    run_foray(path, out, max_units=1)
    assert len(load_receipts(out)) == 1
    assert len(load_receipts(out / "receipts")) == 1
