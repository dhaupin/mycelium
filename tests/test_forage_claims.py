"""Claim selection and duplicate-work rules for the forage colony path.

A colony has no coordinator. `select_claims` reads whichever snapshot a device
holds, so two devices can claim the same shard, and the same device can rerun
one it already finished. The protocol absorbs that rather than preventing it:
claims merge last-write-wins, receipts merge as a union, and the verdict on a
receipt comes from recomputation at verify time, not from the merge.
"""

from __future__ import annotations

import copy
import hashlib
import json

import pytest

from mycelium import colony, forage
from mycelium.lane_lab import build_profile

NOW = "2026-12-28T05:00:00+00:00"


def _foray() -> dict:
    return {
        "schema": "mycelium-foray@1",
        "foray": "claims-test",
        "project": "mycelium-db",
        "corpus": {"profile": "fixed-64", "hash": build_profile("fixed-64")["hash"]},
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6, 7],
            "residual_bits": [5],
            "block": [0],
            "fit": ["per-block-center-scale"],
            "search": ["flat"],
        },
    }


def _shards(foray: dict) -> list[str]:
    return [forage.shard_id(unit, foray) for unit in forage.expand_units(foray)]


def _state_with_claim(foray: dict, shard: str, expires: str, device: str = "other") -> dict:
    return colony.add_claims(
        colony.empty_colony(),
        [{"shard": shard, "foray": foray["foray"], "device": device,
          "issued": NOW, "expires": expires}],
    )


def test_select_claims_skips_a_live_claim():
    foray = _foray()
    busy, free = _shards(foray)
    state = _state_with_claim(foray, busy, "2026-12-28T05:15:00+00:00")
    picked = forage.select_claims(foray, state, "dev-alpha", count=2, now=NOW)
    assert [claim["shard"] for claim in picked] == [free]


def test_select_claims_reissues_an_expired_claim():
    foray = _foray()
    busy, _ = _shards(foray)
    state = _state_with_claim(foray, busy, "2026-12-28T04:45:00+00:00")
    picked = forage.select_claims(foray, state, "dev-alpha", count=2, now=NOW)
    assert busy in [claim["shard"] for claim in picked]


def test_claim_priority_is_sha256_of_device_and_shard():
    foray = _foray()
    device = "dev-alpha"
    picked = forage.select_claims(foray, colony.empty_colony(), device, count=2, now=NOW)
    assert [claim["prio"] for claim in picked] == sorted(claim["prio"] for claim in picked)
    for claim in picked:
        expected = hashlib.sha256(f"{device}:{claim['shard']}".encode()).hexdigest()
        assert claim["prio"] == expected
    again = forage.select_claims(foray, colony.empty_colony(), device, count=2, now=NOW)
    assert [claim["shard"] for claim in again] == [claim["shard"] for claim in picked]


def test_two_devices_on_one_snapshot_collide_on_the_only_free_shard():
    foray = _foray()
    busy, free = _shards(foray)
    snapshot = _state_with_claim(foray, busy, "2026-12-28T05:15:00+00:00")
    picked = [
        forage.select_claims(foray, snapshot, device, count=1, now=NOW)[0]
        for device in ("dev-alpha", "dev-bravo")
    ]
    assert {claim["shard"] for claim in picked} == {free}

    merged = colony.add_claims(colony.add_claims(snapshot, [picked[0]]), [picked[1]])
    assert set(merged["claims"]) == {busy, free}
    assert merged["claims"][free]["device"] in {"dev-alpha", "dev-bravo"}


def test_duplicate_work_keeps_one_claim_and_one_receipt_per_device(tmp_path):
    foray = _foray()
    shard = _shards(foray)[0]
    state = colony.empty_colony()
    metrics = {}
    for device in ("dev-alpha", "dev-bravo"):
        claim = forage.select_claims(foray, state, device, count=1, now=NOW)[0]
        out = tmp_path / device
        forage.run_foray(foray, out, shards=[shard], device=device)
        state = colony.add_claims(state, [dict(claim, shard=shard)])
        state = colony.add_receipts(state, colony.load_receipts(out))
        metrics[device] = next(iter(state["receipts"].values()))["metrics"]

    counts = colony.counts(state)
    assert counts["claims"] == 1
    assert counts["receipts"] == 2
    assert len({receipt["shard"] for receipt in state["receipts"].values()}) == 1
    assert metrics["dev-alpha"] == metrics["dev-bravo"]
    assert {receipt["device"] for receipt in state["receipts"].values()} == {
        "dev-alpha",
        "dev-bravo",
    }


def test_a_rerun_is_a_new_attestation_on_the_same_shard(tmp_path):
    foray = _foray()
    shard = _shards(foray)[0]
    out = tmp_path / "out"
    forage.run_foray(foray, out, shards=[shard], device="dev-alpha")
    receipt = json.loads(next((out / "receipts").glob("*.json")).read_text())

    # wall_ms is inside the hashed body, so it is a new attestation, not a
    # replacement. Coverage therefore counts distinct shards, not receipts.
    rerun = copy.deepcopy(receipt)
    rerun["wall_ms"] = receipt["wall_ms"] + 1.0
    rerun["receipt_hash"] = forage.digest(forage.receipt_body(rerun))
    assert rerun["receipt_hash"] != receipt["receipt_hash"]

    state = colony.add_receipts(colony.add_receipts(colony.empty_colony(), [receipt]), [rerun])
    assert colony.counts(state)["receipts"] == 2
    assert len({item["shard"] for item in state["receipts"].values()}) == 1


def test_a_signed_receipt_with_a_false_metric_merges_and_fails_verify(tmp_path):
    pytest.importorskip("cryptography")
    foray = _foray()
    shard = _shards(foray)[0]
    out = tmp_path / "out"
    forage.run_foray(foray, out, shards=[shard], device="dev-alpha")
    receipt = json.loads(next((out / "receipts").glob("*.json")).read_text())

    seed, public = forage.generate_keypair()
    liar = copy.deepcopy(receipt)
    liar["device"] = "dev-liar"
    liar["metrics"]["recall_at_10"] = 1.0
    liar.pop("receipt_hash")
    liar["receipt_hash"] = forage.digest(forage.receipt_body(liar))
    liar = forage.sign_receipt(liar, seed)

    # Internally consistent and correctly signed: the merge has nothing to check.
    forage.validate_receipt(liar, foray, require_signature=True)
    state = colony.add_receipts(colony.empty_colony(), [liar])
    assert colony.counts(state)["receipts"] == 1

    # Recomputation is the only thing that catches it.
    (out / "receipts" / f"{shard}.json").write_text(json.dumps(liar))
    report = forage.verify_foray(out, require_signature=True)
    assert report["valid"] is False
    assert "does not reproduce" in report["errors"][0]
    assert public in liar["signature"]
