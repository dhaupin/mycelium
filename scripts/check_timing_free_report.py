#!/usr/bin/env python3
"""Check that a fresh timing-free lane sweep matches the committed reference.

The sweep evaluates 56 lanes on a small fixed corpus with ``--timing-free``.
Timestamps, cache flags, millisecond fields, and timing-derived flags are
stripped, so two runs on different machines must produce the same JSON. The
committed reference is ``labs/data/lane_sweep_report_timing_free.json``.

    python scripts/check_timing_free_report.py
    python scripts/check_timing_free_report.py --json
    python scripts/check_timing_free_report.py --candidate /tmp/report.json

Exit 0 is a match, 1 is drift, and 2 is an invalid/missing input.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = "mycelium-timing-free-gate@1"
REFERENCE = ROOT / "labs/data/lane_sweep_report_timing_free.json"
FIXED_SWEEP_ARGS = (
    "--force",
    "--dim",
    "16",
    "--samples",
    "16",
    "--timing-free",
)
REGENERATE_HINT = (
    "regenerate with: python -m experiments.lane_sweep --force --dim 16 "
    "--samples 16 --timing-free --out labs/data/lane_sweep_report_timing_free.json "
    "--scores-out /tmp/lane-timing-free-scores.jsonl"
)


def _reject_constant(value: str):
    raise ValueError(f"non-finite JSON constant: {value}")


def load_json(path: Path) -> dict:
    try:
        data = json.loads(
            Path(path).read_text(encoding="utf-8"), parse_constant=_reject_constant
        )
    except (OSError, json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"cannot read report {path}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"report {path} must be a JSON object")
    return data


def canonical_json(data: dict) -> str:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def compare_reports(reference: dict, candidate: dict) -> dict:
    """Compare two reports as canonical JSON and name the changed lanes."""
    ref_text = canonical_json(reference)
    cand_text = canonical_json(candidate)
    if ref_text == cand_text:
        return {
            "match": True,
            "reference_sha256": _sha256(ref_text),
            "candidate_sha256": _sha256(cand_text),
            "differing_top_level_keys": [],
            "changed_lanes": [],
            "missing_lanes": [],
            "extra_lanes": [],
        }

    ref_keys = set(reference)
    cand_keys = set(candidate)
    differing_keys = sorted(
        key
        for key in ref_keys | cand_keys
        if canonical_json({key: reference.get(key)})
        != canonical_json({key: candidate.get(key)})
    )

    def lane_map(data: dict) -> dict[str, dict]:
        rows = data.get("pareto")
        if not isinstance(rows, list):
            rows = []
        return {
            str(row["lane_id"]): row
            for row in rows
            if isinstance(row, dict) and isinstance(row.get("lane_id"), str)
        }

    ref_lanes = lane_map(reference)
    cand_lanes = lane_map(candidate)
    changed = sorted(
        lane_id
        for lane_id in ref_lanes.keys() & cand_lanes.keys()
        if canonical_json(ref_lanes[lane_id])
        != canonical_json(cand_lanes[lane_id])
    )
    return {
        "match": False,
        "reference_sha256": _sha256(ref_text),
        "candidate_sha256": _sha256(cand_text),
        "differing_top_level_keys": differing_keys,
        "changed_lanes": changed,
        "missing_lanes": sorted(ref_lanes.keys() - cand_lanes.keys()),
        "extra_lanes": sorted(cand_lanes.keys() - ref_lanes.keys()),
    }


def run_sweep(out_path: Path, scores_path: Path) -> Path:
    """Run the fixed small sweep into ``out_path`` and return the report path."""
    out_path = Path(out_path)
    scores_path = Path(scores_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    scores_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "experiments.lane_sweep",
        *FIXED_SWEEP_ARGS,
        "--out",
        str(out_path),
        "--scores-out",
        str(scores_path),
    ]
    try:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"timing-free sweep could not run: {error}") from error
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = detail[-1] if detail else f"exit {completed.returncode}"
        raise RuntimeError(f"timing-free sweep failed: {tail}")
    if not out_path.is_file():
        raise RuntimeError(f"timing-free sweep wrote no report at {out_path}")
    return out_path


def check(
    reference_path: Path = REFERENCE,
    *,
    candidate_path: Path | None = None,
    out_path: Path | None = None,
    scores_path: Path | None = None,
) -> dict:
    reference_path = Path(reference_path)
    reference = load_json(reference_path)
    if candidate_path is not None:
        candidate_file = Path(candidate_path)
        result = compare_reports(reference, load_json(candidate_file))
        result["candidate"] = str(candidate_file)
    elif out_path is not None:
        candidate_file = Path(out_path)
        scores_file = (
            Path(scores_path) if scores_path is not None else candidate_file.with_suffix(".scores.jsonl")
        )
        run_sweep(candidate_file, scores_file)
        result = compare_reports(reference, load_json(candidate_file))
        result["candidate"] = str(candidate_file)
    else:
        with tempfile.TemporaryDirectory(prefix="mycelium-timing-free-") as directory:
            candidate_file = Path(directory) / "report.json"
            scores_file = (
                Path(scores_path)
                if scores_path is not None
                else Path(directory) / "scores.jsonl"
            )
            run_sweep(candidate_file, scores_file)
            result = compare_reports(reference, load_json(candidate_file))
        result["candidate"] = None
    result.update(
        {
            "schema": SCHEMA,
            "ok": bool(result["match"]),
            "reference": str(reference_path),
            "regenerate": REGENERATE_HINT,
        }
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=REFERENCE)
    parser.add_argument(
        "--candidate",
        type=Path,
        default=None,
        help="compare this report instead of running a fresh sweep",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="keep the freshly generated report at this path",
    )
    parser.add_argument("--scores-out", type=Path, default=None)
    parser.add_argument("--json", action="store_true", help="emit one JSON receipt")
    args = parser.parse_args(argv)
    if args.candidate is not None and args.out is not None:
        parser.error("--candidate and --out cannot be used together")
    try:
        result = check(
            args.reference,
            candidate_path=args.candidate,
            out_path=args.out,
            scores_path=args.scores_out,
        )
    except (OSError, ValueError, RuntimeError) as error:
        print(f"timing-free gate: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    elif result["match"]:
        print(f"timing-free report: PASS ({result['reference']})")
    else:
        print("timing-free report: FAIL (drift from the committed reference)")
        if result["differing_top_level_keys"]:
            print("  differing keys: " + ", ".join(result["differing_top_level_keys"]))
        if result["changed_lanes"]:
            print("  changed lanes: " + ", ".join(result["changed_lanes"][:12]))
        if result["missing_lanes"]:
            print("  missing lanes: " + ", ".join(result["missing_lanes"][:12]))
        if result["extra_lanes"]:
            print("  extra lanes: " + ", ".join(result["extra_lanes"][:12]))
        print("  " + REGENERATE_HINT)
    return 0 if result["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
