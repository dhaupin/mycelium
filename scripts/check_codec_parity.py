#!/usr/bin/env python3
"""One-command Python/Node parity gate for codec golden fixtures.

The gate reads data-only ``mycelium-codec-golden@1`` fixtures. It validates the
case shape, runs Python's registered codec on every vector and code, then runs
``scripts/codec_parity_node.mjs`` against shared/codec-core.js. Fixture fields
named ``generator`` or commands are metadata only and are never executed.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FIXTURE_DIR = ROOT / "labs/data/codec_golden"
NODE_SCRIPT = ROOT / "scripts/codec_parity_node.mjs"
SCHEMA = "mycelium-codec-golden@1"
SUMMARY_SCHEMA = "mycelium-codec-parity@1"
TOLERANCE = 1e-5


def _reject_constant(value: str):
    raise ValueError(f"fixture has a non-finite JSON constant: {value}")


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)


def _check_python_fixture(path: Path) -> dict:
    from mycelium.store.codec_registry import codec_from_metadata

    result = {
        "path": str(path),
        "cases": 0,
        "passed": 0,
        "failed": 0,
        "errors": [],
        "results": [],
    }

    def fail(message: str, record: dict | None = None, kind: str | None = None, **extra):
        result["failed"] += 1
        result["errors"].append(message)
        if record is not None:
            record["checks"].append(
                {"kind": kind or "error", "ok": False, "detail": message, **extra}
            )

    try:
        fixture = _load_json(path)
    except Exception as error:
        fail(f"cannot read fixture: {error}")
        return result
    if not isinstance(fixture, dict):
        fail("fixture must be a JSON object")
        return result
    if fixture.get("schema") != SCHEMA:
        fail(f"fixture schema must be {SCHEMA}")
        return result
    cases = fixture.get("cases")
    if not isinstance(cases, list) or not cases:
        fail("fixture must contain at least one case")
        return result
    result["cases"] = len(cases)

    for case_index, entry in enumerate(cases):
        if not isinstance(entry, dict):
            record = {"case": f"case-{case_index}", "codec": None, "checks": []}
            result["results"].append(record)
            fail("case must be an object", record, "case")
            continue
        case_name = entry.get("name")
        if not isinstance(case_name, str) or not case_name:
            case_name = f"case-{case_index}"
        manifest = entry.get("manifest")
        codec_id = manifest.get("codec") if isinstance(manifest, dict) else None
        record = {"case": case_name, "codec": codec_id, "checks": []}
        result["results"].append(record)

        def ok(kind: str, **extra):
            result["passed"] += 1
            record["checks"].append({"kind": kind, "ok": True, **extra})

        if not isinstance(manifest, dict):
            fail(f"{case_name}: manifest: case manifest must be an object", record, "manifest")
            continue
        if not isinstance(codec_id, str) or not codec_id:
            fail(f"{case_name}: manifest: manifest codec must be a non-empty string", record, "manifest")
            continue
        vectors = entry.get("vectors")
        codes_hex = entry.get("codes_hex")
        decoded_hex = entry.get("decoded_hex")
        if not isinstance(vectors, list) or not vectors:
            fail(f"{case_name}: vectors: case vectors must be a non-empty array", record, "vectors")
            continue
        if not isinstance(codes_hex, list) or not isinstance(decoded_hex, list):
            fail(f"{case_name}: shape: case codes_hex and decoded_hex must be arrays", record, "shape")
            continue
        if not (len(vectors) == len(codes_hex) == len(decoded_hex)):
            fail(
                f"{case_name}: shape: vectors, codes_hex, and decoded_hex must have equal length",
                record,
                "shape",
            )
            continue
        try:
            codec = codec_from_metadata(manifest)
        except Exception as error:
            fail(f"{case_name}: manifest: {error}", record, "manifest")
            continue
        dim = manifest.get("dim")
        if isinstance(dim, bool) or not isinstance(dim, int) or dim <= 0:
            fail(f"{case_name}: manifest: manifest dim must be a positive integer", record, "manifest")
            continue
        nbytes = int(getattr(codec, "nbytes", 0))
        if nbytes <= 0:
            fail(f"{case_name}: width: codec did not declare a positive nbytes", record, "width")
            continue
        declared = manifest.get("code_nbytes")
        if declared is not None and int(declared) != nbytes:
            fail(
                f"{case_name}: width: manifest code_nbytes={declared} but codec encodes {nbytes}",
                record,
                "width",
            )
            continue

        try:
            import numpy as np
        except Exception as error:  # pragma: no cover - environment guard
            fail(f"{case_name}: numpy is required for the parity gate: {error}", record, "runtime")
            continue

        for index, (vector, code_hex, decoded_hex_value) in enumerate(
            zip(vectors, codes_hex, decoded_hex)
        ):
            if not isinstance(vector, list) or len(vector) != dim:
                fail(
                    f"{case_name}: vector: vector {index} must have {dim} coordinates",
                    record,
                    "vector",
                    index=index,
                )
                continue
            if not isinstance(code_hex, str) or not _is_lower_hex(code_hex):
                fail(
                    f"{case_name}: code: codes_hex[{index}] must be lowercase hex",
                    record,
                    "code",
                    index=index,
                )
                continue
            if len(code_hex) != nbytes * 2:
                fail(
                    f"{case_name}: width: codes_hex[{index}] has {len(code_hex) // 2} bytes "
                    f"but codec width is {nbytes}",
                    record,
                    "width",
                    index=index,
                )
                continue
            try:
                first = codec.encode(vector).hex()
                second = codec.encode(vector).hex()
                if first != second:
                    fail(
                        f"{case_name}: deterministic: encode {index} was not deterministic",
                        record,
                        "deterministic",
                        index=index,
                    )
                elif first != code_hex:
                    fail(
                        f"{case_name}: encode: encode {index} bytes differ: "
                        f"got {first[:32]} expected {code_hex[:32]}",
                        record,
                        "encode",
                        index=index,
                    )
                else:
                    ok("encode", index=index)
            except Exception as error:
                fail(
                    f"{case_name}: encode: encode {index} failed: {error}",
                    record,
                    "encode",
                    index=index,
                )

            if not isinstance(decoded_hex_value, str) or not _is_lower_hex(decoded_hex_value):
                fail(
                    f"{case_name}: decoded: decoded_hex[{index}] must be lowercase hex",
                    record,
                    "decoded",
                    index=index,
                )
                continue
            if len(decoded_hex_value) != dim * 8:
                fail(
                    f"{case_name}: decoded: decoded_hex[{index}] must hold {dim} "
                    "little-endian float32 values",
                    record,
                    "decoded",
                    index=index,
                )
                continue
            try:
                decoded = np.asarray(
                    codec.decode(bytes.fromhex(code_hex)), dtype=float
                ).reshape(-1)
                if decoded.shape != (dim,):
                    fail(
                        f"{case_name}: decode: decode {index} returned shape {decoded.shape}, "
                        f"expected ({dim},)",
                        record,
                        "decode",
                        index=index,
                    )
                    continue
                expected = np.frombuffer(
                    bytes.fromhex(decoded_hex_value), dtype="<f4"
                ).astype(float)
                mismatch = None
                for coordinate, (got, want) in enumerate(zip(decoded, expected)):
                    if not math.isfinite(float(got)):
                        mismatch = f"coordinate {coordinate} is non-finite"
                        break
                    tolerance = TOLERANCE * max(1.0, abs(float(want)))
                    if abs(float(got) - float(want)) > tolerance:
                        mismatch = (
                            f"coordinate {coordinate}: got {float(got)} expected "
                            f"{float(want)} (tolerance {tolerance})"
                        )
                        break
                if mismatch:
                    fail(
                        f"{case_name}: decode: decode {index} mismatch: {mismatch}",
                        record,
                        "decode",
                        index=index,
                    )
                else:
                    ok("decode", index=index)
            except Exception as error:
                fail(
                    f"{case_name}: decode: decode {index} failed: {error}",
                    record,
                    "decode",
                    index=index,
                )
    return result


def _is_lower_hex(value: str) -> bool:
    return bool(value) and len(value) % 2 == 0 and all(
        character in "0123456789abcdef" for character in value
    )


def _run_node(fixtures: list[Path], node: str, node_script: Path) -> dict:
    command = [node, str(node_script)]
    for path in fixtures:
        command.extend(["--fixture", str(path)])
    try:
        completed = subprocess.run(
            command,
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as error:
        return {
            "schema": SUMMARY_SCHEMA,
            "runtime": "node",
            "fixtures": [],
            "cases": 0,
            "passed": 0,
            "failed": 1,
            "results": [],
            "errors": [f"cannot run node: {error}"],
        }
    try:
        payload = json.loads(completed.stdout)
    except Exception as error:
        return {
            "schema": SUMMARY_SCHEMA,
            "runtime": "node",
            "fixtures": [],
            "cases": 0,
            "passed": 0,
            "failed": 1,
            "results": [],
            "errors": [
                f"node did not emit JSON ({error}); exit={completed.returncode}; "
                f"stderr={completed.stderr.strip()}"
            ],
        }
    if completed.returncode not in (0, 1):
        payload.setdefault("errors", []).append(
            f"node exited with {completed.returncode}: {completed.stderr.strip()}"
        )
        payload["failed"] = int(payload.get("failed", 0)) + 1
    return payload


def _collect_fixtures(args_fixtures: list[Path], include_all: bool) -> list[Path]:
    selected: list[Path] = []
    if args_fixtures:
        selected.extend(args_fixtures)
    if include_all or not args_fixtures:
        selected.extend(sorted(FIXTURE_DIR.glob("*.json")))
    unique: list[Path] = []
    seen: set[str] = set()
    for path in selected:
        key = str(path.resolve())
        if key not in seen:
            seen.add(key)
            unique.append(path.resolve())
    return unique


def run_gate(
    fixtures: list[Path],
    *,
    node: str | None = "node",
    node_script: Path = NODE_SCRIPT,
) -> dict:
    fixture_results = [_check_python_fixture(path) for path in fixtures]
    python_summary = {
        "schema": SUMMARY_SCHEMA,
        "runtime": "python",
        "fixtures": [
            {
                "path": item["path"],
                "cases": item["cases"],
                "passed": item["passed"],
                "failed": item["failed"],
            }
            for item in fixture_results
        ],
        "cases": sum(item["cases"] for item in fixture_results),
        "passed": sum(item["passed"] for item in fixture_results),
        "failed": sum(item["failed"] for item in fixture_results),
        "results": fixture_results,
    }
    node_summary = None
    if fixtures:
        if node is None or shutil.which(node) is None:
            node_summary = {
                "schema": SUMMARY_SCHEMA,
                "runtime": "node",
                "fixtures": [],
                "cases": 0,
                "passed": 0,
                "failed": 1,
                "results": [],
                "errors": [f"node executable not found: {node!r}"],
            }
        else:
            node_summary = _run_node(fixtures, node, node_script)
    else:
        python_summary["failed"] += 1
        python_summary["errors"] = ["no golden fixture files were found"]

    results = list(fixture_results)
    if node_summary and node_summary.get("results"):
        for node_item in node_summary["results"]:
            matching = next(
                (
                    item
                    for item in results
                    if Path(item["path"]).resolve() == Path(node_item["path"]).resolve()
                ),
                None,
            )
            if matching is not None:
                matching["node"] = node_item
            else:
                results.append({"node": node_item})
    summary = {
        "schema": SUMMARY_SCHEMA,
        "fixtures": python_summary["fixtures"],
        "cases": python_summary["cases"],
        "passed": python_summary["passed"]
        + (int(node_summary.get("passed", 0)) if node_summary else 0),
        "failed": python_summary["failed"]
        + (int(node_summary.get("failed", 0)) if node_summary else 0),
        "results": results,
        "python": {
            "passed": python_summary["passed"],
            "failed": python_summary["failed"],
        },
        "node": node_summary,
        "errors": python_summary.get("errors", []),
    }
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--fixture",
        action="append",
        type=Path,
        default=[],
        help="golden fixture JSON (repeatable)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="include every JSON fixture under labs/data/codec_golden/",
    )
    parser.add_argument("--json", action="store_true", help="emit one JSON object")
    parser.add_argument("--node", default="node", help="Node executable (default: node)")
    parser.add_argument(
        "--node-script",
        default=str(NODE_SCRIPT),
        type=Path,
        help="Node parity adapter script",
    )
    args = parser.parse_args(argv)
    fixtures = _collect_fixtures(args.fixture, args.all)
    summary = run_gate(fixtures, node=args.node, node_script=args.node_script)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        for item in summary["results"]:
            python_item = item if "case" not in item else None
            if python_item is not None:
                # Python per-fixture result.
                line = (
                    f"{'PASS' if python_item['failed'] == 0 else 'FAIL'} "
                    f"py {python_item['path']}: {python_item['cases']} cases, "
                    f"{python_item['passed']} passed, {python_item['failed']} failed"
                )
                print(line)
                for error in python_item.get("errors", []):
                    print(f"  - {error}")
        node = summary.get("node")
        if node:
            for item in node.get("results", []):
                print(
                    f"{'PASS' if item.get('failed', 0) == 0 else 'FAIL'} "
                    f"node {item.get('path', '?')}: {item.get('cases', 0)} cases, "
                    f"{item.get('passed', 0)} passed, {item.get('failed', 0)} failed"
                )
                for error in item.get("errors", []):
                    print(f"  - {error}")
            for error in node.get("errors", []):
                print(f"  - node: {error}")
        print(
            f"summary: {summary['cases']} cases, {summary['passed']} checks passed, "
            f"{summary['failed']} failed across {len(summary['fixtures'])} fixture(s)"
        )
    return 0 if summary["failed"] == 0 and summary["cases"] > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
