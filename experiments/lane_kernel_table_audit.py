#!/usr/bin/env python3
"""Audit the Python and edge JavaScript lane kernel tables.

This is a data-only check. It reads the one Python kernel table in
``mycelium/store/lane_spec.py`` and the one JavaScript kernel table in
``web/functions/api/lanes/_lane.js``, then runs both validation/normalization
paths across the full kernel bit-width matrix and a set of invalid cases.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mycelium import cli, lane_select
from mycelium.store import lane_spec, receipt
from mycelium.store.codecs import CODECS

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const lane = await import(pathToFileURL(`${process.cwd()}/web/functions/api/lanes/_lane.js`).href);
const {
  KERNEL_TABLE,
  KERNEL_NAMES,
  KERNEL_BLOCKS,
  KERNEL_FAMILIES,
  KERNEL_CODECS,
  HIGH_RECALL_KERNELS,
  HIGH_RECALL_CODECS,
  RESIDUAL_CODECS,
  normalizeSpec,
  parseLaneId,
  laneId,
  specHash,
} = lane;
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const input = JSON.parse(Buffer.concat(chunks).toString("utf8"));
const specs = [];
for (const raw of input.specs) {
  try {
    const normalized = normalizeSpec(raw);
    specs.push({
      ok: true,
      spec: normalized,
      lane_id: laneId(normalized),
      spec_hash: await specHash(normalized),
    });
  } catch (error) {
    specs.push({ ok: false, error: String(error?.message ?? error) });
  }
}
const lane_ids = input.lane_ids.map((value) => parseLaneId(value));
console.log(JSON.stringify({
  table: KERNEL_TABLE,
  derived: {
    KERNEL_NAMES,
    KERNEL_BLOCKS,
    KERNEL_FAMILIES,
    KERNEL_CODECS,
    HIGH_RECALL_KERNELS,
    HIGH_RECALL_CODECS,
    RESIDUAL_CODECS,
  },
  specs,
  lane_ids,
}));
"""


def _valid_raw_specs() -> list[dict]:
    raw_specs: list[dict] = []
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        if kernel_spec.residual_bits[1] == 0:
            residuals = [0]
        else:
            residuals = list(
                range(kernel_spec.residual_bits[0], kernel_spec.residual_bits[1] + 1)
            )
        for base_bits in range(kernel_spec.base_bits[0], kernel_spec.base_bits[1] + 1):
            for residual_bits in residuals:
                raw_specs.append(
                    lane_spec.LaneSpec(kernel, 64, base_bits, residual_bits).to_dict()
                )
        default_residual = 0 if kernel == "d4" else kernel_spec.default_residual_bits
        raw_specs.extend(
            [
                lane_spec.LaneSpec(
                    kernel,
                    64,
                    6,
                    default_residual,
                    transform="hadamard",
                    transform_seed=123,
                ).to_dict(),
                lane_spec.LaneSpec(
                    kernel,
                    64,
                    6,
                    default_residual,
                    search=lane_spec.SearchSpec(
                        policy="ivf", candidate_budget=128, nprobe=8, rerank="exact"
                    ),
                    visibility="private",
                ).to_dict(),
                lane_spec.LaneSpec(
                    kernel,
                    64,
                    6,
                    default_residual,
                    transform="hadamard",
                    transform_seed=7,
                    search=lane_spec.SearchSpec(
                        policy="adc", candidate_budget=16, nprobe=0, rerank="decoded"
                    ),
                    visibility="private",
                ).to_dict(),
            ]
        )
    # Defaults, strings, and case folding are accepted and normalized by both
    # runtimes to the same canonical spec.
    raw_specs.extend(
        [
            {"kernel": "d4", "dim": 64, "base_bits": 6},
            {"kernel": "e8", "dim": 64, "base_bits": 6, "residual_bits": 5},
            {
                "kernel": "E8-HP",
                "dim": "64",
                "base_bits": "6",
                "residual_bits": "10",
                "block": 8,
                "spec": "1",
            },
            {
                "kernel": "e8",
                "dim": 64,
                "base_bits": 6,
                "residual_bits": 5,
                "search": {
                    "spec": 1,
                    "policy": "flat",
                    "candidate_budget": 0,
                    "nprobe": 0,
                    "rerank": "none",
                },
            },
        ]
    )
    # Keep first occurrences in a stable order.
    seen = set()
    unique = []
    for raw in raw_specs:
        key = json.dumps(raw, sort_keys=True)
        if key not in seen:
            seen.add(key)
            unique.append(raw)
    return unique


def _invalid_raw_specs() -> list[dict]:
    invalid: list[dict] = [
        {},
        {"kernel": "x8", "dim": 64, "base_bits": 6, "residual_bits": 5},
        {"kernel": "constructor", "dim": 64, "base_bits": 6, "residual_bits": 0},
        {"kernel": "__proto__", "dim": 64, "base_bits": 6, "residual_bits": 0},
    ]
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        default_residual = 0 if kernel == "d4" else kernel_spec.default_residual_bits
        base = {
            "kernel": kernel,
            "dim": 64,
            "base_bits": 6,
            "residual_bits": default_residual,
        }
        wrong_block = 8 if kernel_spec.block == 4 else 4
        residuals = (
            [1, 2, 8]
            if kernel == "d4"
            else (
                [0, 1, 9]
                if kernel == "e8"
                else [0, 1, 17, 18]
            )
        )
        invalid.extend(
            [
                {**base, "block": wrong_block},
                {**base, "dim": 0},
                {**base, "dim": -64},
                {**base, "dim": 63},
                {**base, "dim": 60 if kernel_spec.block == 8 else 62},
                {**base, "base_bits": 1},
                {**base, "base_bits": 9},
                {**base, "spec": 2},
                {**base, "fit": "other"},
                {**base, "packing": "other"},
                {**base, "transform": "dct"},
                {**base, "transform": "hadamard", "transform_seed": -1},
                {**base, "transform": "hadamard", "transform_seed": 2**32},
                {**base, "transform": "hadamard", "transform_spec": 2},
                {**base, "transform": "identity", "transform_seed": 1},
                {**base, "search": {"policy": "hnsw"}},
                {**base, "search": {"policy": "ivf", "candidate_budget": -1}},
                {**base, "search": {"policy": "ivf", "nprobe": -1}},
                {**base, "search": {"policy": "ivf", "rerank": "magic"}},
                {**base, "visibility": "shared"},
            ]
        )
        invalid.extend(
            {**base, "residual_bits": value} for value in residuals
        )
        invalid.append(
            {key: value for key, value in base.items() if key != "base_bits"}
        )
        invalid.append(
            {key: value for key, value in base.items() if key != "kernel"}
        )
    return invalid


def _valid_lane_ids(valid_raw_specs: list[dict]) -> list[str]:
    lane_ids: list[str] = []
    seen = set()
    for raw in valid_raw_specs:
        spec = lane_spec.LaneSpec.from_dict(raw)
        lane_id = spec.lane_id()
        if lane_id not in seen:
            seen.add(lane_id)
            lane_ids.append(lane_id)
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        residual = 0 if kernel == "d4" else kernel_spec.default_residual_bits
        extra = [
            lane_spec.LaneSpec(kernel, 64, 6, residual, transform="hadamard", transform_seed=42),
            lane_spec.LaneSpec(
                kernel,
                64,
                6,
                residual,
                search=lane_spec.SearchSpec(
                    policy="ivf", candidate_budget=64, nprobe=8, rerank="exact"
                ),
                visibility="private",
            ),
            lane_spec.LaneSpec(
                kernel,
                64,
                6,
                residual,
                transform="hadamard",
                transform_seed=42,
                search=lane_spec.SearchSpec(
                    policy="flat", candidate_budget=5, nprobe=0, rerank="none"
                ),
                visibility="private",
            ),
        ]
        for spec in extra:
            lane_id = spec.lane_id()
            if lane_id not in seen:
                seen.add(lane_id)
                lane_ids.append(lane_id)
    return lane_ids


def _invalid_lane_ids() -> list[str]:
    invalid = [
        "d4.v1.d64.b4.q9",
        "d4.v1.d64.b4.q1",
        "d4.v1.d64.b8.q2",
        "d4.v1.d064.b4.q2",
        "e8.v1.d64.b8.q5",
        "e8.v1.d64.b8.q5.r1",
        "e8.v1.d64.b8.q5.r0",
        "d4.v1.d64.b4.q2.r0",
        "x8.v1.d64.b8.q5.r5",
        "d4.v1.d62.b4.q2",
        "d4.v2.d64.b4.q2",
        "E8.v1.d64.b8.q6.r5",
        "constructor.v1.d64.b8.q6.r5",
        "e8.v1.d64.b8.q6.r5.search-v1-flat-c0-n0-rnone",
        "e8.v1.d64.b8.q6.r5.search-v1-hnsw-c128-n8-rexact",
        "e8.v1.d64.b8.q6.r5.t1-hadamard-s0123",
        "e8.v1.d64.b8.q6.r5.private.extra",
    ]
    for kernel, kernel_spec in lane_spec.KERNEL_TABLE.items():
        wrong_block = 8 if kernel_spec.block == 4 else 4
        residual_suffix = "" if kernel == "d4" else ".r5" if kernel == "e8" else ".r10"
        residual_values = (
            ["", ".r0", ".r5"]
            if kernel == "d4"
            else [".r0", ".r1", ".r9", ".r010"]
            if kernel == "e8"
            else ["", ".r0", ".r1", ".r17", ".r010"]
        )
        for residual in residual_values:
            invalid.append(
                f"{kernel}.v1.d64.b{wrong_block}.q6{residual_suffix or residual}"
            )
            invalid.append(
                f"{kernel}.v1.d64.b{kernel_spec.block}.q1{residual}"
            )
            invalid.append(
                f"{kernel}.v1.d64.b{kernel_spec.block}.q9{residual}"
            )
        if kernel == "d4":
            invalid.append("d4.v1.d64.b4.q6.r0")
        invalid.extend(
            [
                f"{kernel}.v01.d64.b{kernel_spec.block}.q6{residual_suffix}",
                f"{kernel}.v1.d064.b{kernel_spec.block}.q6{residual_suffix}",
                f"{kernel}.v1.d64.b0{kernel_spec.block}.q6{residual_suffix}",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q06{residual_suffix}",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q6{residual_suffix}.t2-hadamard-s123",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q6{residual_suffix}.t1-hadamard-s-1",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q6{residual_suffix}.search-v2-ivf-c64-n8-rexact",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q6{residual_suffix}.search-v1-ivf-c-1-n8-rexact",
                f"{kernel}.v1.d64.b{kernel_spec.block}.q6{residual_suffix}.search-v1-ivf-c64-n8-rbad",
            ]
        )
    return sorted(set(invalid))


def _python_derived() -> dict:
    return {
        "KERNEL_NAMES": list(lane_spec.KERNEL_NAMES),
        "KERNEL_BLOCKS": dict(lane_spec.KERNEL_BLOCKS),
        "KERNEL_FAMILIES": dict(lane_spec.KERNEL_FAMILIES),
        "KERNEL_CODECS": dict(lane_spec.KERNEL_CODECS),
        "HIGH_RECALL_KERNELS": list(lane_spec.HIGH_RECALL_KERNELS),
        "HIGH_RECALL_CODECS": list(lane_spec.HIGH_RECALL_CODECS),
        "RESIDUAL_CODECS": sorted(lane_spec.RESIDUAL_CODECS),
    }


def run_audit() -> dict:
    if shutil.which("node") is None:
        raise RuntimeError("node is required for the lane kernel table audit")
    valid_specs = _valid_raw_specs()
    invalid_specs = _invalid_raw_specs()
    valid_ids = _valid_lane_ids(valid_specs)
    invalid_ids = _invalid_lane_ids()
    payload = {
        "specs": [*valid_specs, *invalid_specs],
        "lane_ids": [*valid_ids, *invalid_ids],
    }
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", NODE_SCRIPT],
        cwd=ROOT,
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"node audit failed: {proc.stderr or proc.stdout}")
    js = json.loads(proc.stdout)
    mismatches: list[str] = []

    table = {name: spec.to_dict() for name, spec in lane_spec.KERNEL_TABLE.items()}
    if table != js["table"]:
        mismatches.append("JavaScript KERNEL_TABLE disagrees with Python KERNEL_TABLE")
    python_derived = _python_derived()
    js_derived = js["derived"]
    js_derived["RESIDUAL_CODECS"] = sorted(js_derived["RESIDUAL_CODECS"])
    if python_derived != js_derived:
        mismatches.append("Python and JavaScript derived kernel views disagree")

    # Python consumer constants must all be views of the one table.
    if cli.CODEC_CHOICES != tuple(CODECS) or cli.CODEC_CHOICES != lane_spec.CODEC_CHOICES:
        mismatches.append("CLI CODEC_CHOICES is not derived from the codec/kernel table")
    if cli.HIGH_RECALL_CODECS != lane_spec.HIGH_RECALL_CODECS:
        mismatches.append("CLI HIGH_RECALL_CODECS disagrees with the kernel table")
    if cli.KERNEL_NAMES != lane_spec.KERNEL_NAMES:
        mismatches.append("CLI kernel choices disagree with the kernel table")
    if lane_select.HIGH_RECALL_KERNELS != lane_spec.HIGH_RECALL_KERNELS:
        mismatches.append("lane_select HIGH_RECALL_KERNELS disagrees with the kernel table")
    if receipt.RESIDUAL_CODECS != lane_spec.RESIDUAL_CODECS:
        mismatches.append("receipt RESIDUAL_CODECS disagrees with the kernel table")

    js_specs = js["specs"]
    valid_results = js_specs[: len(valid_specs)]
    invalid_results = js_specs[len(valid_specs) :]
    hash_checks = 0
    for index, raw in enumerate(valid_specs):
        result = valid_results[index]
        spec = lane_spec.LaneSpec.from_dict(raw)
        canonical = spec.to_dict()
        if not result.get("ok"):
            mismatches.append(f"JS rejected valid spec #{index}: {result.get('error')}")
            continue
        if canonical != result["spec"]:
            mismatches.append(f"normalized spec mismatch at #{index}: {canonical} != {result['spec']}")
        if spec.lane_id() != result["lane_id"]:
            mismatches.append(f"lane_id mismatch at #{index}: {spec.lane_id()} != {result['lane_id']}")
        if spec.spec_hash() != result["spec_hash"]:
            mismatches.append(f"spec_hash mismatch at #{index}: {spec.spec_hash()} != {result['spec_hash']}")
        hash_checks += 1
    valid_rejections = 0
    for index, raw in enumerate(invalid_specs):
        result = invalid_results[index]
        try:
            lane_spec.LaneSpec.from_dict(raw)
        except (ValueError, KeyError, TypeError):
            python_ok = False
        else:
            python_ok = True
        if python_ok:
            mismatches.append(f"Python accepted invalid spec #{index}: {raw}")
        if result.get("ok"):
            mismatches.append(f"JS accepted invalid spec #{index}: {raw}")
        if not python_ok and not result.get("ok"):
            valid_rejections += 1

    js_lane_ids = js["lane_ids"]
    valid_lane_results = js_lane_ids[: len(valid_ids)]
    invalid_lane_results = js_lane_ids[len(valid_ids) :]
    parsed_checks = 0
    for index, lane_id in enumerate(valid_ids):
        parsed = lane_spec.LaneSpec.from_lane_id(lane_id)
        result = valid_lane_results[index]
        if result is None:
            mismatches.append(f"JS rejected valid lane id {lane_id}")
            continue
        expected = {
            "lane_id": parsed.lane_id(),
            "kernel": parsed.kernel,
            "dim": parsed.dim,
            "base_bits": parsed.base_bits,
            "residual_bits": parsed.residual_bits,
            "visibility": parsed.visibility,
        }
        if parsed.transform != "identity":
            expected.update(
                {
                    "transform": parsed.transform,
                    "transform_seed": parsed.transform_seed,
                    "transform_spec": parsed.transform_spec,
                }
            )
        if not parsed.search.is_default:
            expected["search"] = parsed.search.to_dict()
        if expected != result:
            mismatches.append(f"parsed lane id mismatch for {lane_id}: {expected} != {result}")
        parsed_checks += 1
    invalid_lane_rejections = 0
    for index, lane_id in enumerate(invalid_ids):
        result = invalid_lane_results[index]
        try:
            lane_spec.LaneSpec.from_lane_id(lane_id)
        except ValueError:
            python_ok = False
        else:
            python_ok = True
        if python_ok:
            mismatches.append(f"Python accepted invalid lane id {lane_id}")
        if result is not None:
            mismatches.append(f"JS accepted invalid lane id {lane_id}: {result}")
        if not python_ok and result is None:
            invalid_lane_rejections += 1

    pins = {}
    for kernel in lane_spec.HIGH_RECALL_KERNELS:
        spec = lane_spec.LaneSpec(kernel, 64, 6, 10)
        pins[spec.lane_id()] = spec.spec_hash()

    return {
        "schema": "mycelium-lane-kernel-tables@1",
        "task": "T285-CORE-HPDZ8",
        "kernel_table": table,
        "derived": {"python": python_derived, "javascript": js_derived},
        "parity": {
            "valid_specs": len(valid_specs),
            "invalid_specs": len(invalid_specs),
            "hash_checks": hash_checks,
            "valid_rejections": valid_rejections,
            "valid_lane_ids": len(valid_ids),
            "parsed_lane_id_checks": parsed_checks,
            "invalid_lane_ids": len(invalid_ids),
            "invalid_lane_rejections": invalid_lane_rejections,
            "mismatches": mismatches,
        },
        "pins": pins,
        "passed": not mismatches,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write the audit JSON here")
    args = parser.parse_args(argv)
    report = run_audit()
    text = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
