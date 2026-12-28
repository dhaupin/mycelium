"""Read-only local views of work, devices, and official-pool progress.

The views never write a chain and never choose a default. They read the local
receipt directory or a colony snapshot the caller already decrypted.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .colony import load_receipts
from .forage import expand_units
from .pools import official_pools
from .store.lane_spec import LaneSpec

WORK_SCHEMA = "mycelium-work@1"
DEVICES_SCHEMA = "mycelium-devices@1"


def _pool_index() -> dict[str, str]:
    return {pool["foray"]["foray"]: pool["id"] for pool in official_pools()}


def _row(receipt: dict, pools: dict[str, str]) -> dict:
    spec = LaneSpec.from_dict(receipt["spec"])
    metrics = receipt["metrics"]
    return {
        "shard": receipt["shard"],
        "foray": receipt["foray"],
        "pool": pools.get(receipt["foray"]),
        "lane_id": spec.lane_id(),
        "device": receipt.get("device"),
        "signed": bool(receipt.get("signature")),
        "bytes_per_code": metrics.get("bytes_per_code"),
        "recall_at_10": metrics.get("recall_at_10"),
        "mse": metrics.get("mse"),
        "query_count": metrics.get("query_count"),
    }


def work_summary(folder) -> dict:
    root = Path(folder)
    receipts = load_receipts(root)
    pools = _pool_index()
    rows = [_row(receipt, pools) for receipt in receipts]
    grouped: dict[str, dict] = {}
    for row in rows:
        bucket = grouped.setdefault(
            row["foray"],
            {
                "foray": row["foray"],
                "pool": row["pool"],
                "shards": set(),
                "receipts": 0,
                "signed": 0,
                "lanes": set(),
            },
        )
        bucket["shards"].add(row["shard"])
        bucket["receipts"] += 1
        bucket["signed"] += int(row["signed"])
        bucket["lanes"].add(row["lane_id"])
    forays = []
    for bucket in grouped.values():
        bucket["units"] = len(bucket.pop("shards"))
        bucket["lanes"] = sorted(bucket.pop("lanes"))
        forays.append(bucket)
    forays.sort(key=lambda item: (item["pool"] or "", item["foray"]))
    return {
        "schema": WORK_SCHEMA,
        "dir": str(root),
        "receipts": len(rows),
        "signed": sum(1 for row in rows if row["signed"]),
        "unsigned": sum(1 for row in rows if not row["signed"]),
        "forays": forays,
        "rows": rows,
    }


def _latest_live_shard(claims: dict, device_id: str, now: str) -> str | None:
    """The device's newest unexpired claim shard, or None."""
    best = None
    for claim in claims.values():
        if claim.get("device") != device_id:
            continue
        shard = claim.get("shard")
        expires = str(claim.get("expires") or "")
        if not shard or (expires and expires <= now):
            continue
        key = (expires, str(claim.get("issued") or ""), str(shard))
        if best is None or key > best[0]:
            best = (key, shard)
    return best[1] if best else None


def device_view(
    state: dict, this_device: str | None = None, *, now: str | None = None
) -> dict:
    receipts = Counter(
        receipt.get("device") for receipt in state["receipts"].values()
    )
    claims = Counter(claim.get("device") for claim in state["claims"].values())
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows = []
    for device_id, record in state["devices"].items():
        rows.append(
            {
                "id": device_id,
                "name": record.get("name", device_id),
                "lastSeen": record.get("lastSeen"),
                "currentShard": record.get("currentShard")
                or _latest_live_shard(state["claims"], device_id, stamp),
                "claims": claims.get(device_id, 0),
                "receipts": receipts.get(device_id, 0),
                "this": device_id == this_device,
            }
        )
    rows.sort(key=lambda row: (row["name"], row["id"]))
    return {
        "schema": DEVICES_SCHEMA,
        "roster": len(rows),
        "thisDevice": this_device,
        "devices": rows,
    }


def pool_progress(folder) -> dict:
    root = Path(folder)
    receipts = load_receipts(root)
    done: dict[str, set[str]] = defaultdict(set)
    signed: Counter[str] = Counter()
    counts: Counter[str] = Counter()
    for receipt in receipts:
        sid = receipt["shard"]
        foray = receipt["foray"]
        done[foray].add(sid)
        counts[foray] += 1
        signed[foray] += int(bool(receipt.get("signature")))
    rows = []
    for pool in official_pools():
        foray = pool["foray"]
        name = foray["foray"]
        rows.append(
            {
                "id": pool["id"],
                "title": pool["title"],
                "foray": name,
                "corpus": foray["corpus"]["profile"],
                "units": len(expand_units(foray)),
                "done": len(done.get(name, ())),
                "receipts": counts.get(name, 0),
                "signed": signed.get(name, 0),
            }
        )
    return {
        "schema": "mycelium-pools@1",
        "dir": str(root),
        "units": sum(row["units"] for row in rows),
        "done": sum(row["done"] for row in rows),
        "receipts": len(receipts),
        "pools": rows,
    }
