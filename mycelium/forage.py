"""Local forager: run one pinned foray and write a receipt per unit.

A foray is a corpus pin, a code/harness pin, and a grid of lane specs. This
module expands the grid, evaluates each unit, writes data-only receipts, and
optionally signs each receipt with an Ed25519 key. Signing never carries the
key; it arrives from the caller as a base64url seed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from .lane_lab import build_profile, evaluate_lane
from .store.lane_spec import LaneSpec, SearchSpec

FORAY_SCHEMA = "mycelium-foray@1"
RECEIPT_SCHEMA = "mycelium-forage-receipt@1"
GRID_KEYS = ("kernel", "dim", "base_bits", "residual_bits", "block", "fit", "packing")
GRID_DEFAULTS = {
    "residual_bits": [0],
    "block": [0],
    "fit": ["per-block-center-scale"],
    "packing": ["little-endian-contiguous"],
}
DETERMINISTIC_METRICS = (
    "bytes_per_code",
    "compression_ratio",
    "mse",
    "recall_at_10",
    "query_count",
    "self_hit",
)
SIGNATURE_PREFIX = "ed25519"
SIGNATURE_EXCLUDED = ("receipt_hash", "signature")


class ForageError(ValueError):
    """A foray or receipt cannot be trusted."""


def _reject_constant(value: str):
    raise ForageError(f"foray JSON contains non-JSON constant {value}")


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def receipt_body(receipt: dict) -> dict:
    return {
        key: value
        for key, value in receipt.items()
        if key not in SIGNATURE_EXCLUDED
    }


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64u_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _ed25519():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise ForageError(
            "signing needs cryptography; install mycelium-db[forage]"
        ) from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey


def generate_keypair() -> tuple[str, str]:
    """A new base64url Ed25519 seed and its public key."""
    serialization, Ed25519PrivateKey, _ = _ed25519()
    key = Ed25519PrivateKey.generate()
    private = key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return _b64u(private), _b64u(public)


def sign_receipt(receipt: dict, private_key: str) -> dict:
    serialization, Ed25519PrivateKey, _ = _ed25519()
    try:
        key = Ed25519PrivateKey.from_private_bytes(_b64u_decode(private_key))
    except (ValueError, TypeError) as exc:
        raise ForageError("signing key must be a base64url Ed25519 seed") from exc
    public = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    signature = key.sign(str(receipt["receipt_hash"]).encode("ascii"))
    receipt["signature"] = (
        f"{SIGNATURE_PREFIX}:{_b64u(public)}:{_b64u(signature)}"
    )
    return receipt


def verify_receipt_signature(receipt: dict) -> bool:
    value = receipt.get("signature")
    if not value:
        return False
    _, _, Ed25519PublicKey = _ed25519()
    try:
        prefix, public_b64, signature_b64 = value.split(":")
        if prefix != SIGNATURE_PREFIX:
            raise ValueError("unsupported signature")
        public = Ed25519PublicKey.from_public_bytes(_b64u_decode(public_b64))
        public.verify(
            _b64u_decode(signature_b64),
            str(receipt["receipt_hash"]).encode("ascii"),
        )
    except (ValueError, TypeError, KeyError) as exc:
        raise ForageError("malformed receipt signature") from exc
    except Exception as exc:
        raise ForageError("receipt signature does not verify") from exc
    return True


def _now_iso(now: str | None = None) -> str:
    return now or datetime.now(timezone.utc).isoformat(timespec="seconds")


def select_claims(
    foray: dict,
    state: dict,
    device_id: str,
    *,
    count: int = 1,
    ttl_minutes: int = 15,
    now: str | None = None,
) -> list[dict]:
    """Pick up to ``count`` free shards, ordered by this device's priority."""
    if int(count) < 1:
        raise ForageError("count must be positive")
    if int(ttl_minutes) < 1:
        raise ForageError("ttl_minutes must be positive")
    issued = _now_iso(now)
    expires = (
        datetime.fromisoformat(issued.replace("Z", "+00:00"))
        + timedelta(minutes=int(ttl_minutes))
    ).isoformat(timespec="seconds")
    candidates = []
    for unit in expand_units(foray):
        sid = shard_id(unit, foray)
        existing = (state.get("claims") or {}).get(sid)
        if existing and str(existing.get("expires", "")) > issued:
            continue
        priority = hashlib.sha256(f"{device_id}:{sid}".encode()).hexdigest()
        candidates.append(
            {
                "shard": sid,
                "foray": foray["foray"],
                "device": device_id,
                "issued": issued,
                "expires": expires,
                "prio": priority,
            }
        )
    candidates.sort(key=lambda claim: claim["prio"])
    return candidates[: int(count)]


def load_foray(path) -> dict:
    data = json.loads(
        Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
    )
    if not isinstance(data, dict):
        raise ForageError("foray must be a JSON object")
    if data.get("schema") != FORAY_SCHEMA:
        raise ForageError(f"foray schema must be {FORAY_SCHEMA}")
    if not isinstance(data.get("foray"), str) or not data["foray"]:
        raise ForageError("foray is missing foray")
    for key in ("corpus", "pins", "grid"):
        if not isinstance(data.get(key), dict):
            raise ForageError(f"foray is missing {key}")
    corpus = data["corpus"]
    for key in ("profile", "hash"):
        if not isinstance(corpus.get(key), str) or not corpus[key]:
            raise ForageError(f"foray corpus is missing {key}")
    pins = data["pins"]
    for key in ("code", "harness"):
        if not isinstance(pins.get(key), str) or not pins[key]:
            raise ForageError(f"foray pins is missing {key}")
    grid = data["grid"]
    for key in ("kernel", "dim", "base_bits"):
        if not isinstance(grid.get(key), list) or not grid[key]:
            raise ForageError(f"foray grid is missing {key}")
    return data


def expand_units(foray: dict) -> list[dict]:
    grid = dict(foray["grid"])
    for key, default in GRID_DEFAULTS.items():
        if key not in grid:
            grid[key] = default
    keys = [key for key in GRID_KEYS if key in grid]
    units = []
    for values in product(*(grid[key] for key in keys)):
        units.append(dict(zip(keys, values)))
    return units


def shard_id(unit: dict, foray: dict) -> str:
    return digest(
        {
            "foray": foray["foray"],
            "corpus": foray["corpus"]["hash"],
            "pins": foray["pins"],
            "unit": unit,
        }
    )


def _spec(unit: dict) -> LaneSpec:
    search = unit.get("search", "flat")
    return LaneSpec(
        kernel=str(unit["kernel"]),
        dim=int(unit["dim"]),
        base_bits=int(unit["base_bits"]),
        residual_bits=int(unit.get("residual_bits") or 0),
        block=int(unit.get("block") or 0),
        fit=str(unit.get("fit") or "per-block-center-scale"),
        packing=str(unit.get("packing") or "little-endian-contiguous"),
        search=SearchSpec(policy=str(search)),
    )


def _metrics(measured: dict) -> dict:
    return {key: measured[key] for key in DETERMINISTIC_METRICS if key in measured}


def run_foray(
    foray_path,
    out_dir,
    *,
    max_units: int | None = None,
    device: str = "local",
    signing_key: str | None = None,
    shards: list[str] | None = None,
) -> dict:
    foray = load_foray(foray_path)
    profile = build_profile(foray["corpus"]["profile"])
    if profile["hash"] != foray["corpus"]["hash"]:
        raise ForageError("corpus hash does not match the foray pin")
    units = expand_units(foray)
    if shards:
        wanted = set(shards)
        units = [unit for unit in units if shard_id(unit, foray) in wanted]
        if not units:
            raise ForageError("no units match the requested shards")
    if max_units is not None:
        if int(max_units) < 1:
            raise ForageError("max_units must be positive")
        units = units[: int(max_units)]
    out = Path(out_dir)
    receipts = out / "receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    written = []
    for unit in units:
        sid = shard_id(unit, foray)
        spec = _spec(unit)
        started = time.perf_counter()
        measured = evaluate_lane(spec, profile)
        wall_ms = round((time.perf_counter() - started) * 1000, 3)
        receipt = {
            "schema": RECEIPT_SCHEMA,
            "shard": sid,
            "foray": foray["foray"],
            "unit": unit,
            "spec": spec.to_dict(),
            "corpus": foray["corpus"],
            "pins": foray["pins"],
            "device": device,
            "wall_ms": wall_ms,
            "metrics": _metrics(measured),
        }
        receipt["receipt_hash"] = digest(receipt)
        if signing_key:
            sign_receipt(receipt, signing_key)
        target = receipts / f"{sid}.json"
        target.write_text(f"{json.dumps(receipt, indent=2)}\n", encoding="utf-8")
        written.append(
            {
                "shard": sid,
                "lane_id": spec.lane_id(),
                "signed": bool(receipt.get("signature")),
            }
        )
    (out / "foray.json").write_text(
        f"{json.dumps(foray, indent=2, sort_keys=True)}\n", encoding="utf-8"
    )
    return {
        "foray": foray["foray"],
        "corpus": profile["hash"],
        "units": len(units),
        "written": len(written),
        "signed": bool(signing_key),
        "out": str(out),
        "receipts": written,
    }


def verify_foray(out_dir, *, require_signature: bool = False) -> dict:
    out = Path(out_dir)
    foray = load_foray(out / "foray.json")
    profile = build_profile(foray["corpus"]["profile"])
    if profile["hash"] != foray["corpus"]["hash"]:
        raise ForageError("corpus hash does not match the foray pin")
    errors = []
    checked = 0
    unsigned = 0
    for path in sorted((out / "receipts").glob("*.json")):
        receipt = json.loads(path.read_text(encoding="utf-8"))
        checked += 1
        if receipt.get("receipt_hash") != digest(receipt_body(receipt)):
            errors.append(f"{path.name}: receipt hash does not match its body")
            continue
        if receipt.get("signature"):
            try:
                verify_receipt_signature(receipt)
            except ForageError as exc:
                errors.append(f"{path.name}: {exc}")
                continue
        else:
            unsigned += 1
            if require_signature:
                errors.append(f"{path.name}: receipt is unsigned")
                continue
        if receipt.get("shard") != shard_id(receipt["unit"], foray):
            errors.append(f"{path.name}: shard id does not match the unit and pins")
            continue
        measured = _metrics(evaluate_lane(_spec(receipt["unit"]), profile))
        for key, expected in receipt.get("metrics", {}).items():
            actual = measured.get(key)
            if actual is None or abs(float(actual) - float(expected)) > 1e-12:
                errors.append(
                    f"{path.name}: {key} does not reproduce ({expected} != {actual})"
                )
        if len(errors) > 20:
            break
    return {
        "valid": not errors,
        "checked": checked,
        "unsigned": unsigned,
        "errors": errors,
        "out": str(out),
    }
