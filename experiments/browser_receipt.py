"""T44a: validate the data-only receipt emitted by the browser lab.

This checks structure and provenance only. A receipt is not verified until a
trusted job recomputes its lanes. The legacy `{type: "done"}` export is accepted
so the first device run remains readable.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from mycelium import __version__
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-browser-job@1"
LEGACY_SCHEMA = "legacy-browser-job@0"
DEFAULT_TASK = "local-synthetic-56"
MAX_CALIBRATION_KIND = 64
MAX_CALIBRATION_OPS = 100000
MAX_CALIBRATION_DIM = 4096
MAX_CALIBRATION_MS = 60000


def _normalize_calibration(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("calibration must be an object")
    kind = raw.get("kind")
    ops = raw.get("ops")
    dim = raw.get("dim")
    elapsed = raw.get("elapsed_ms")
    if not isinstance(kind, str) or not 1 <= len(kind) <= MAX_CALIBRATION_KIND:
        raise ValueError(
            f"calibration.kind must be a string of 1..{MAX_CALIBRATION_KIND} characters"
        )
    if isinstance(ops, bool) or not isinstance(ops, int) or not 1 <= ops <= MAX_CALIBRATION_OPS:
        raise ValueError(f"calibration.ops must be an integer in 1..{MAX_CALIBRATION_OPS}")
    if isinstance(dim, bool) or not isinstance(dim, int) or not 1 <= dim <= MAX_CALIBRATION_DIM:
        raise ValueError(f"calibration.dim must be an integer in 1..{MAX_CALIBRATION_DIM}")
    if (
        isinstance(elapsed, bool)
        or not isinstance(elapsed, (int, float))
        or not math.isfinite(elapsed)
        or not 0 < elapsed <= MAX_CALIBRATION_MS
    ):
        raise ValueError(
            f"calibration.elapsed_ms must be a finite number in (0, {MAX_CALIBRATION_MS}]"
        )
    return {"kind": kind, "ops": ops, "dim": dim, "elapsed_ms": float(elapsed)}


def _normalize(data: dict[str, Any]) -> dict[str, Any]:
    if data.get("schema") == SCHEMA:
        schema = SCHEMA
    elif data.get("type") == "done":
        schema = LEGACY_SCHEMA
    else:
        raise ValueError("not a browser job receipt")
    runs = int(data.get("runs", 1))
    calibration = _normalize_calibration(data.get("calibration"))
    pareto_ids = list(data.get("pareto_ids", []))
    pareto_set = set(pareto_ids)
    rows = []
    for raw in data.get("rows", []):
        row = dict(raw)
        row.setdefault("runs", runs)
        row.setdefault("pareto_runs", 1 if row.get("lane_id") in pareto_set else 0)
        rows.append(row)
    receipt = {
        "schema": schema,
        "task_id": data.get("task_id", DEFAULT_TASK),
        "codec_version": data.get("codec_version", __version__),
        "network": data.get("network", False),
        "verification": data.get("verification", False),
        "runs": runs,
        "elapsed_ms": data.get("elapsed_ms"),
        "corpus": data.get("corpus", {}),
        "best_bytes": data.get("best_bytes"),
        "pareto_ids": pareto_ids,
        "rows": rows,
    }
    if calibration is not None:
        receipt["calibration"] = calibration
    return receipt


def validate(data: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {}, ["receipt must be a JSON object"]
    try:
        receipt = _normalize(data)
    except (TypeError, ValueError) as exc:
        return {}, [str(exc)]
    if receipt["runs"] < 1 or receipt["runs"] > 1000:
        errors.append("runs must be 1..1000")
    if receipt["network"]:
        errors.append("browser receipts must be local-only (network=false)")
    corpus = receipt["corpus"]
    if (
        isinstance(corpus, dict)
        and "high_recall" in corpus
        and not isinstance(corpus["high_recall"], bool)
    ):
        errors.append("corpus.high_recall must be a boolean")
    rows = receipt["rows"]
    if not rows:
        errors.append("receipt has no rows")
    seen: set[str] = set()
    for row in rows:
        lane_id = row.get("lane_id")
        if not isinstance(lane_id, str):
            errors.append("row has no lane_id")
            continue
        if lane_id in seen:
            errors.append(f"duplicate lane {lane_id}")
        seen.add(lane_id)
        try:
            LaneSpec.from_lane_id(lane_id)
        except ValueError as exc:
            errors.append(f"{lane_id}: {exc}")
        for key in ("bytes", "mse", "recall_at_10", "runs", "pareto_runs"):
            if key not in row:
                errors.append(f"{lane_id}: missing {key}")
        if not isinstance(row.get("bytes"), int) or row.get("bytes", 0) <= 0:
            errors.append(f"{lane_id}: bytes must be a positive integer")
        for key in ("mse", "recall_at_10"):
            value = row.get(key)
            if not isinstance(value, (int, float)) or not math.isfinite(value):
                errors.append(f"{lane_id}: {key} must be finite")
        if not 0 <= row.get("recall_at_10", -1) <= 1:
            errors.append(f"{lane_id}: recall_at_10 must be 0..1")
        if row.get("runs") != receipt["runs"]:
            errors.append(f"{lane_id}: runs must match receipt runs")
        if not 0 <= row.get("pareto_runs", -1) <= receipt["runs"]:
            errors.append(f"{lane_id}: pareto_runs out of range")
    if len(receipt["pareto_ids"]) != len(set(receipt["pareto_ids"])):
        errors.append("pareto_ids contains duplicates")
    if not set(receipt["pareto_ids"]).issubset(seen):
        errors.append("pareto_ids references an unknown lane")
    return receipt, errors


def load(path: str | Path) -> tuple[dict[str, Any], list[str]]:
    return validate(json.loads(Path(path).read_text(encoding="utf-8")))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", nargs="?", default=str(ROOT / "labs/data/browser_receipt_example.json"))
    args = parser.parse_args()
    receipt, errors = load(args.receipt)
    rows = receipt.get("rows", [])
    summary = {
        "valid": not errors,
        "schema": receipt.get("schema"),
        "task_id": receipt.get("task_id"),
        "runs": receipt.get("runs"),
        "lanes": len(rows),
        "pareto": len(receipt.get("pareto_ids", [])),
        "verified": receipt.get("verification", False),
        "errors": errors,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))
    raise SystemExit(0 if not errors else 1)


if __name__ == "__main__":
    main()
