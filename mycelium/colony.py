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

from .forage import validate_receipt

COLONY_SCHEMA = "mycelium-colony@1"
SECTIONS = ("devices", "delegations", "forays", "claims", "receipts", "summaries")


class ColonyError(ValueError):
    """A colony snapshot or receipt cannot be merged."""


def _reject_constant(value: str):
    raise ValueError(f"colony JSON contains non-JSON constant {value}")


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
        section = state.get(key)
        if not isinstance(section, dict):
            raise ColonyError(f"colony snapshot is missing {key}")
        for entry_key, record in section.items():
            if not isinstance(entry_key, str) or not isinstance(record, dict):
                raise ColonyError(
                    f"colony snapshot {key} records must be objects"
                )
            if key == "claims":
                shard = record.get("shard")
                if not isinstance(shard, str) or not shard:
                    raise ColonyError("colony claim record is missing shard")
            elif key == "forays":
                version = record.get("version", 0)
                if isinstance(version, bool) or not isinstance(version, int):
                    raise ColonyError("colony foray version must be an integer")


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


def _receipt_key(record: dict) -> str:
    value = record.get("receipt_hash")
    if not isinstance(value, str) or not value:
        raise ColonyError("colony receipt is missing receipt_hash")
    return value


def _claim_key(record: dict) -> str:
    return record["shard"]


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
    out["claims"] = _merge_lww(
        _keyed(left["claims"], _claim_key),
        _keyed(right["claims"], _claim_key),
        _claim_clock,
    )
    left_receipts = _keyed(left["receipts"], _receipt_key)
    right_receipts = _keyed(right["receipts"], _receipt_key)
    for receipt in left_receipts.values():
        validate_receipt(receipt)
    for receipt in right_receipts.values():
        validate_receipt(receipt)
    out["receipts"] = _merge_lww(
        left_receipts,
        right_receipts,
        _receipt_key,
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
        try:
            validate_receipt(receipt)
        except ValueError as exc:
            raise ColonyError(str(exc)) from None
        batch[receipt["receipt_hash"]] = receipt
    return merge(state, {**empty_colony(), "receipts": batch})


def add_claims(state: dict, claims) -> dict:
    batch = {}
    for claim in claims:
        if (
            not isinstance(claim, dict)
            or not isinstance(claim.get("shard"), str)
            or not claim["shard"]
            or not isinstance(claim.get("device"), str)
            or not claim["device"]
        ):
            raise ColonyError("claim needs a shard and a device")
        batch[claim["shard"]] = claim
    return merge(state, {**empty_colony(), "claims": batch})


def load_receipts(folder) -> list[dict]:
    root = Path(folder)
    if (root / "receipts").is_dir():
        root = root / "receipts"
        paths = sorted(root.glob("*.json"))
    elif (root / "forays").is_dir():
        paths = sorted((root / "forays").glob("*/receipts/*.json"))
    else:
        paths = sorted(root.glob("*.json"))
    receipts = []
    for path in paths:
        try:
            receipt = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
            validate_receipt(receipt)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            raise ColonyError(f"{path.name}: {exc}") from None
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
