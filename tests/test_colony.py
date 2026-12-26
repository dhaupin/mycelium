"""Tests for pure colony merge rules."""

from __future__ import annotations

import pytest

from mycelium.colony import ColonyError, add_device, add_receipts, empty_colony, merge
from mycelium.forage import RECEIPT_SCHEMA, digest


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


def test_receipts_are_a_union_and_bad_hashes_are_refused():
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "shard": "s1",
        "metrics": {"bytes_per_code": 198},
    }
    receipt["receipt_hash"] = digest(receipt)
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
