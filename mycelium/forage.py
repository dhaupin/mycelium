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
import math
import os
import time
from datetime import datetime, timedelta, timezone
from itertools import product
from pathlib import Path

from .lane_lab import build_profile, evaluate_lane
from .store.lane_spec import LaneSpec, SearchSpec

FORAY_SCHEMA = "mycelium-foray@1"
RECEIPT_SCHEMA = "mycelium-forage-receipt@1"
GRID_KEYS = (
    "kernel",
    "dim",
    "base_bits",
    "residual_bits",
    "block",
    "fit",
    "packing",
    "search",
)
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
        if isinstance(existing, dict) and str(existing.get("expires", "")) > issued:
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


def validate_foray(data: dict) -> None:
    """Validate a foray object without reading or mutating it."""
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
    for key in GRID_KEYS:
        if key in grid and (not isinstance(grid[key], list) or not grid[key]):
            raise ForageError(f"foray grid {key} must be a non-empty list")


def load_foray(path) -> dict:
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, ValueError, RecursionError) as error:
        raise ForageError(f"cannot read foray {path}: {error}") from None
    validate_foray(data)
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


def observed_code_pin() -> str | None:
    """The commit/build the caller says it is running, if it declares one."""
    return os.environ.get("MYCELIUM_CODE_PIN") or os.environ.get("MYCELIUM_GIT_COMMIT")


def check_code_pin(foray: dict) -> None:
    actual = observed_code_pin()
    expected = str(foray["pins"].get("code", ""))
    if actual and actual != expected:
        raise ForageError(
            f"code pin is {expected!r} but this process is {actual!r}"
        )


def _unit_in_grid(unit: dict, foray: dict) -> bool:
    """True when ``unit`` is exactly one unit expanded from the foray grid."""
    grid = foray.get("grid")
    if not isinstance(grid, dict):
        return False
    merged = dict(grid)
    for key, default in GRID_DEFAULTS.items():
        merged.setdefault(key, default)
    expected = [key for key in GRID_KEYS if key in merged]
    if set(unit) != set(expected):
        return False
    for key in expected:
        choices = merged[key]
        if not isinstance(choices, list):
            return False
        try:
            wanted = canonical(unit[key])
        except (TypeError, ValueError):
            return False
        matched = False
        for choice in choices:
            try:
                if canonical(choice) == wanted:
                    matched = True
                    break
            except (TypeError, ValueError):
                continue
        if not matched:
            return False
    return True


def validate_receipt(
    receipt: dict,
    foray: dict | None = None,
    *,
    require_signature: bool = False,
) -> None:
    """Bind a receipt to its claimed unit, spec, foray, corpus, and pins."""
    if not isinstance(receipt, dict):
        raise ForageError("receipt must be a JSON object")
    if receipt.get("schema") != RECEIPT_SCHEMA:
        raise ForageError(f"receipt schema must be {RECEIPT_SCHEMA}")
    for field in ("shard", "foray", "unit", "spec", "corpus", "pins", "metrics"):
        if field not in receipt:
            raise ForageError(f"receipt is missing {field}")
    try:
        expected_hash = digest(receipt_body(receipt))
    except (TypeError, ValueError, RecursionError) as exc:
        raise ForageError(f"receipt is not strict JSON: {exc}") from None
    if receipt.get("receipt_hash") != expected_hash:
        raise ForageError("receipt hash does not match its body")
    if receipt.get("signature"):
        verify_receipt_signature(receipt)
    elif require_signature:
        raise ForageError("receipt is unsigned")

    unit = receipt["unit"]
    if not isinstance(unit, dict):
        raise ForageError("receipt unit must be an object")
    try:
        expected_spec = _spec(unit).to_dict()
    except (KeyError, TypeError, ValueError) as exc:
        raise ForageError(f"receipt unit is not a valid lane: {exc}") from None
    if receipt["spec"] != expected_spec:
        raise ForageError("receipt spec does not match its unit")

    if foray is not None:
        if receipt["foray"] != foray["foray"]:
            raise ForageError("receipt foray does not match the manifest")
        if receipt["corpus"] != foray["corpus"]:
            raise ForageError("receipt corpus does not match the manifest")
        if receipt["pins"] != foray["pins"]:
            raise ForageError("receipt pins do not match the manifest")
        if not _unit_in_grid(unit, foray):
            raise ForageError("receipt unit is not part of the foray grid")
        expected_shard = shard_id(unit, foray)
    else:
        expected_shard = shard_id(
            unit,
            {
                "foray": receipt["foray"],
                "corpus": receipt["corpus"],
                "pins": receipt["pins"],
            },
        )
    if receipt["shard"] != expected_shard:
        raise ForageError("receipt shard does not match its unit and pins")

    metrics = receipt["metrics"]
    if not isinstance(metrics, dict):
        raise ForageError("receipt metrics must be an object")
    for key in DETERMINISTIC_METRICS:
        if key not in metrics:
            raise ForageError(f"receipt is missing metric {key}")
        value = metrics[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ForageError(f"receipt metric {key} is not numeric")
        if not math.isfinite(float(value)):
            raise ForageError(f"receipt metric {key} is not finite")


def run_foray(
    foray_path,
    out_dir,
    *,
    max_units: int | None = None,
    device: str = "local",
    signing_key: str | None = None,
    shards: list[str] | None = None,
) -> dict:
    if isinstance(foray_path, dict):
        foray = foray_path
        validate_foray(foray)
    else:
        foray = load_foray(foray_path)
    check_code_pin(foray)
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


def _verify_one(root: Path, *, require_signature: bool) -> dict:
    foray = load_foray(root / "foray.json")
    check_code_pin(foray)
    profile = build_profile(foray["corpus"]["profile"])
    if profile["hash"] != foray["corpus"]["hash"]:
        raise ForageError("corpus hash does not match the foray pin")
    errors = []
    checked = 0
    unsigned = 0
    for path in sorted((root / "receipts").glob("*.json")):
        checked += 1
        try:
            receipt = json.loads(
                path.read_text(encoding="utf-8"),
                parse_constant=_reject_constant,
            )
            if isinstance(receipt, dict) and not receipt.get("signature"):
                unsigned += 1
            validate_receipt(receipt, foray, require_signature=require_signature)
            measured = _metrics(evaluate_lane(_spec(receipt["unit"]), profile))
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        for key in DETERMINISTIC_METRICS:
            expected = receipt["metrics"][key]
            actual = measured.get(key)
            if actual is None or abs(float(actual) - float(expected)) > 1e-12:
                errors.append(
                    f"{path.name}: {key} does not reproduce ({expected} != {actual})"
                )
        if len(errors) > 20:
            break
    return {"checked": checked, "unsigned": unsigned, "errors": errors}


def verify_foray(out_dir, *, require_signature: bool = False) -> dict:
    out = Path(out_dir)
    if (out / "foray.json").is_file():
        roots = [out]
    else:
        roots = [path.parent for path in sorted((out / "forays").glob("*/foray.json"))]
    if not roots:
        raise ForageError("no foray.json found in the output")
    checked = unsigned = 0
    errors = []
    for root in roots:
        result = _verify_one(root, require_signature=require_signature)
        checked += result["checked"]
        unsigned += result["unsigned"]
        errors.extend(
            f"{root.name}/{error}" if len(roots) > 1 else error
            for error in result["errors"]
        )
        if len(errors) > 20:
            break
    return {
        "valid": not errors,
        "checked": checked,
        "unsigned": unsigned,
        "errors": errors[:20],
        "out": str(out),
    }
