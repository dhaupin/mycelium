"""Colony records and their pure merge rules.

The Gistory relay carries opaque snapshots; this module decides what a colony
snapshot means. Receipts are a union, claims are last-write-wins with an expiry,
and the rest merge on their natural clock. Nothing here signs or verifies a
receipt; :mod:`mycelium.forage` owns the receipt shape and recomputation.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path

from .forage import RECEIPT_SCHEMA, digest, receipt_body

COLONY_SCHEMA = "mycelium-colony@1"
SECTIONS = ("devices", "delegations", "forays", "claims", "receipts", "summaries")


class ColonyError(ValueError):
    """A colony snapshot or receipt cannot be merged."""


def empty_colony() -> dict:
    return {
        "schema": COLONY_SCHEMA,
        "devices": {},
        "delegations": {},
        "forays": {},
        "claims": {},
        "receipts": {},
        "summaries": {},
    }


def _check(state: dict) -> None:
    if not isinstance(state, dict):
        raise ColonyError("colony snapshot must be a JSON object")
    if state.get("schema") != COLONY_SCHEMA:
        raise ColonyError(f"colony schema must be {COLONY_SCHEMA}")
    for key in SECTIONS:
        if not isinstance(state.get(key), dict):
            raise ColonyError(f"colony snapshot is missing {key}")


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _later(candidate, current, clock) -> bool:
    if current is None:
        return True
    left, right = clock(candidate), clock(current)
    if left != right:
        return left > right
    return _canonical(candidate) > _canonical(current)


def _merge_lww(left: dict, right: dict, clock) -> dict:
    out = dict(left)
    for key, record in right.items():
        if _later(record, out.get(key), clock):
            out[key] = record
    return out


def _claim_clock(record: dict):
    return (str(record.get("expires", "")), str(record.get("device", "")))


def _delegation_key(record: dict) -> str:
    return f"{record.get('device')}|{record.get('scope')}"


def _keyed(records: dict, key) -> dict:
    return {key(record): record for record in records.values()}


def merge(left: dict, right: dict) -> dict:
    _check(left)
    _check(right)
    out = empty_colony()
    out["devices"] = _merge_lww(
        left["devices"], right["devices"], lambda r: str(r.get("lastSeen", ""))
    )
    out["delegations"] = _merge_lww(
        _keyed(left["delegations"], _delegation_key),
        _keyed(right["delegations"], _delegation_key),
        lambda r: str(r.get("expires", "")),
    )
    out["forays"] = _merge_lww(
        left["forays"], right["forays"], lambda r: int(r.get("version", 0))
    )
    out["claims"] = _merge_lww(left["claims"], right["claims"], _claim_clock)
    out["receipts"] = _merge_lww(
        left["receipts"], right["receipts"], lambda r: str(r.get("receipt_hash", ""))
    )
    out["summaries"] = _merge_lww(
        left["summaries"], right["summaries"], lambda r: str(r.get("generatedAt", ""))
    )
    return out


def add_device(
    state: dict,
    *,
    device_id: str,
    name: str,
    current_shard: str | None = None,
    now: str | None = None,
) -> dict:
    record = {
        "id": device_id,
        "name": name,
        "lastSeen": now or datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if current_shard:
        record["currentShard"] = current_shard
    return merge(state, {**empty_colony(), "devices": {device_id: record}})


def add_receipts(state: dict, receipts) -> dict:
    batch = {}
    for receipt in receipts:
        if receipt.get("schema") != RECEIPT_SCHEMA:
            raise ColonyError(f"receipt schema must be {RECEIPT_SCHEMA}")
        if receipt.get("receipt_hash") != digest(receipt_body(receipt)):
            raise ColonyError("receipt hash does not match its body")
        batch[receipt["receipt_hash"]] = receipt
    return merge(state, {**empty_colony(), "receipts": batch})


def add_claims(state: dict, claims) -> dict:
    batch = {}
    for claim in claims:
        if not claim.get("shard") or not claim.get("device"):
            raise ColonyError("claim needs a shard and a device")
        batch[claim["shard"]] = claim
    return merge(state, {**empty_colony(), "claims": batch})


def load_receipts(folder) -> list[dict]:
    root = Path(folder)
    if (root / "receipts").is_dir():
        root = root / "receipts"
    receipts = []
    for path in sorted(root.glob("*.json")):
        receipt = json.loads(path.read_text(encoding="utf-8"))
        if receipt.get("schema") != RECEIPT_SCHEMA:
            raise ColonyError(f"{path.name}: not a forage receipt")
        if receipt.get("receipt_hash") != digest(receipt_body(receipt)):
            raise ColonyError(f"{path.name}: receipt hash does not match its body")
        receipts.append(receipt)
    return receipts


def counts(state: dict) -> dict:
    _check(state)
    return {
        "devices": len(state["devices"]),
        "delegations": len(state["delegations"]),
        "forays": len(state["forays"]),
        "claims": len(state["claims"]),
        "receipts": len(state["receipts"]),
        "summaries": len(state["summaries"]),
    }


def clone(state: dict) -> dict:
    _check(state)
    return copy.deepcopy(state)
