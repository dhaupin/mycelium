#!/usr/bin/env python3
"""Triage codec and lane submission issues from their data-only JSON.

This script never executes a command, imports a module named by the issue, or
fetches a URL from the issue. It reads the issue body, extracts a fenced JSON
block, validates its shape with the repository validators, and reports one
label for the workflow to apply. Untrusted strings are only data.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TRIAGE_SCHEMA = "mycelium-issue-triage@1"
LANE_SCHEMA = "mycelium-lane-submission@1"
CODEC_SCHEMA = "mycelium-algo-submission@1"
KNOWN_SCHEMAS = {LANE_SCHEMA: "lane", CODEC_SCHEMA: "codec"}
MAX_BODY_BYTES = 256 * 1024
MAX_BLOCKS = 8

LABELS = {
    "valid": "submission-valid",
    "invalid": "submission-invalid",
    "needs-json": "submission-needs-json",
}

JSON_FENCE = re.compile(r"```json[ \t]*\r?\n(.*?)```", re.IGNORECASE | re.DOTALL)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
RAW_PLACEHOLDER = re.compile(r"^\{\s*\.\.\.\s*\}$")
TEMPLATE_STRINGS = frozenset(
    {
        "...",
        "…",
        "family.name",
        "registered-codec-id",
        "<lane-id>",
        "<name>",
        "<family>.<name>",
    }
)


class StrictJSONError(ValueError):
    """The fenced block is not strict JSON."""


def _reject_constant(value: str) -> Any:
    raise StrictJSONError(f"non-finite JSON number: {value}")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise StrictJSONError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_strict_json(text: str) -> Any:
    return json.loads(
        text,
        parse_constant=_reject_constant,
        object_pairs_hook=_no_duplicate_keys,
    )


def strip_placeholder_blocks(body: str) -> list[str]:
    blocks = []
    for match in JSON_FENCE.finditer(body):
        raw = match.group(1).strip()
        if not raw:
            continue
        if RAW_PLACEHOLDER.match(raw) or raw == "{...}":
            continue
        blocks.append(raw)
    return blocks


def _looks_like_template_object(data: dict[str, Any]) -> bool:
    values = []
    for key in ("id", "codec_id", "description", "spec_hash"):
        value = data.get(key)
        if isinstance(value, str):
            values.append(value.strip())
    if any(value in TEMPLATE_STRINGS for value in values):
        return True
    schema = data.get("schema")
    if schema == CODEC_SCHEMA and data.get("id") == "family.name":
        return True
    if schema == LANE_SCHEMA and not isinstance(data.get("metrics"), dict):
        return True
    return False


def extract_json_candidates(body: str) -> tuple[list[dict[str, Any]], list[str], int]:
    """Return parsed objects, parse errors, and the raw fenced block count."""
    blocks = strip_placeholder_blocks(body)
    candidates: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, raw in enumerate(blocks[:MAX_BLOCKS], start=1):
        try:
            parsed = parse_strict_json(raw)
        except Exception as error:
            errors.append(f"JSON block {index}: {error}")
            continue
        if not isinstance(parsed, dict):
            errors.append(f"JSON block {index}: top-level JSON must be an object")
            continue
        if _looks_like_template_object(parsed):
            continue
        candidates.append(parsed)
    return candidates, errors, len(blocks)


def detect_kind(title: str, body: str, candidates: list[dict[str, Any]]) -> str:
    lowered_title = title.strip().lower()
    if lowered_title.startswith("lane result"):
        return "lane"
    if lowered_title.startswith("codec proposal") or lowered_title.startswith(
        "codec or lane proposal"
    ):
        return "codec"
    if re.search(r"^#{2,3}\s*result json\s*$", body, re.IGNORECASE | re.MULTILINE):
        return "lane"
    if re.search(
        r"^#{2,3}\s*data-only proposal json\s*$", body, re.IGNORECASE | re.MULTILINE
    ):
        return "codec"
    schemas = {
        data.get("schema") for data in candidates if isinstance(data.get("schema"), str)
    }
    if LANE_SCHEMA in schemas and CODEC_SCHEMA not in schemas:
        return "lane"
    if CODEC_SCHEMA in schemas and LANE_SCHEMA not in schemas:
        return "codec"
    if LANE_SCHEMA in body and CODEC_SCHEMA not in body:
        return "lane"
    if CODEC_SCHEMA in body and LANE_SCHEMA not in body:
        return "codec"
    return "unknown"


def validate_lane(data: dict[str, Any]) -> tuple[list[str], list[str], dict[str, Any]]:
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    try:
        from mycelium.lane_lab import validate_submission_data
    except Exception as error:
        return [f"lane validator is unavailable: {error}"], warnings, checks
    try:
        receipt = validate_submission_data(data)
    except Exception as error:
        return [f"lane submission is invalid: {error}"], warnings, checks
    checks.update(receipt.get("checks") or {})
    if "status" in receipt:
        checks["status"] = receipt["status"]
    errors = [str(error) for error in receipt.get("errors") or []]
    if not receipt.get("valid") and not errors:
        errors.append("lane submission failed validation")
    return errors, warnings, checks


def validate_codec(data: dict[str, Any]) -> tuple[list[str], list[str], dict[str, Any]]:
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    try:
        from mycelium.store.algo_registry import (
            ManifestError,
            submission_codec_entry,
            validate_submission,
        )
    except Exception as error:
        return [f"codec validator is unavailable: {error}"], warnings, checks
    try:
        normalized = validate_submission(data)
    except ManifestError as error:
        return [str(error)], warnings, checks
    except Exception as error:
        return [f"codec submission is invalid: {error}"], warnings, checks
    checks["proposal_id"] = normalized.get("id")
    checks["codec_id"] = normalized.get("codec_id")
    checks["proposal_type"] = normalized.get("proposal_type", "codec")
    try:
        entry = submission_codec_entry(normalized)
        checks["codec_registered"] = True
        checks["algorithm_id"] = entry.id
    except ManifestError:
        checks["codec_registered"] = False
        warnings.append(
            "codec_id is not registered in-process; the shape is valid and needs "
            "maintainer review before an arena run"
        )
    except Exception:
        checks["codec_registered"] = False
        warnings.append("codec_id is not registered in-process")
    return [], warnings, checks


def triage_issue(
    title: str,
    body: str,
    *,
    kind: str = "auto",
    body_bytes: int | None = None,
) -> dict[str, Any]:
    if kind not in {"auto", "lane", "codec"}:
        raise ValueError("kind must be auto, lane, or codec")
    size = len(body.encode("utf-8")) if body_bytes is None else body_bytes
    if size > MAX_BODY_BYTES:
        result = "invalid"
        detected = kind if kind in {"lane", "codec"} else "unknown"
        return _receipt(detected, result, [f"issue body exceeds {MAX_BODY_BYTES} bytes"], [], {})

    body = HTML_COMMENT.sub("", body)
    candidates, parse_errors, block_count = extract_json_candidates(body)
    marker = detect_kind(title, body, candidates)
    detected = kind if kind in {"lane", "codec"} else marker
    if detected == "unknown":
        if candidates or parse_errors:
            detected = marker
        elif marker == "unknown":
            return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})
    if detected == "unknown":
        return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})
    if detected not in {"lane", "codec"}:
        return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})

    expected_schema = LANE_SCHEMA if detected == "lane" else CODEC_SCHEMA
    warnings: list[str] = []
    checks: dict[str, Any] = {"blocks": block_count}
    if parse_errors and not candidates:
        return _receipt(detected, "invalid", parse_errors, warnings, checks)
    if not candidates:
        return _receipt(detected, "needs-json", [], warnings, checks)

    recognized = [
        data for data in candidates if data.get("schema") in KNOWN_SCHEMAS
    ]
    if len(candidates) > len(recognized):
        warnings.append("ignored extra fenced JSON without a recognized schema")
    if not recognized:
        schemas = sorted(
            {
                str(data.get("schema"))
                for data in candidates
                if data.get("schema") is not None
            }
        )
        detail = f" (found: {', '.join(schemas)})" if schemas else ""
        return _receipt(
            detected,
            "invalid",
            [f"submission schema must be {expected_schema}{detail}"],
            warnings,
            checks,
        )
    recognized_schemas = {data["schema"] for data in recognized}
    if len(recognized_schemas) > 1:
        return _receipt(
            detected,
            "invalid",
            ["issue contains JSON for more than one submission schema"],
            warnings,
            checks,
        )
    selected = recognized[0]
    if len(recognized) > 1:
        warnings.append("issue contains multiple JSON blocks for the same schema; used the first")
    if selected.get("schema") != expected_schema:
        return _receipt(
            detected,
            "invalid",
            [
                f"issue looks like a {detected} submission but the JSON schema is "
                f"{selected.get('schema')} (expected {expected_schema})"
            ],
            warnings,
            checks,
        )
    if parse_errors:
        warnings.append("ignored a malformed extra JSON block")

    if detected == "lane":
        errors, lane_warnings, lane_checks = validate_lane(selected)
        warnings.extend(lane_warnings)
        checks.update(lane_checks)
    else:
        errors, codec_warnings, codec_checks = validate_codec(selected)
        warnings.extend(codec_warnings)
        checks.update(codec_checks)
    result = "valid" if not errors else "invalid"
    return _receipt(detected, result, errors, warnings, checks)


def _receipt(
    kind: str,
    result: str,
    errors: list[str],
    warnings: list[str],
    checks: dict[str, Any],
) -> dict[str, Any]:
    label = LABELS.get(result, "")
    labels = [label] if label and kind in {"lane", "codec"} else []
    return {
        "schema": TRIAGE_SCHEMA,
        "ok": result != "invalid",
        "kind": kind,
        "result": result,
        "errors": errors,
        "warnings": warnings,
        "labels": labels,
        "checks": checks,
    }


def _summary_text(value: Any) -> str:
    text = re.sub(r"[\r\n\t]+", " ", str(value))
    text = text.replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")
    return text[:400]


def markdown_summary(receipt: dict[str, Any]) -> str:
    lines = [
        "## Issue JSON triage",
        "",
        f"- **Kind:** {receipt.get('kind', 'unknown')}",
        f"- **Result:** {receipt.get('result', 'unknown')}",
        f"- **Labels:** {', '.join(receipt.get('labels') or []) or 'none'}",
    ]
    errors = receipt.get("errors") or []
    warnings = receipt.get("warnings") or []
    if errors:
        lines.append("- **Errors:**")
        lines.extend(f"  - {_summary_text(error)}" for error in errors)
    if warnings:
        lines.append("- **Warnings:**")
        lines.extend(f"  - {_summary_text(warning)}" for warning in warnings)
    if "codec_registered" in (receipt.get("checks") or {}):
        lines.append(
            "- **Codec registered in-process:** "
            + ("yes" if receipt["checks"]["codec_registered"] else "no")
        )
    lines.extend(
        [
            "",
            "This check reads data only. It never runs the JSON command, imports a "
            "submitted module, or fetches a URL.",
            "",
        ]
    )
    return "\n".join(lines)


def _write_github_output(path: Path, receipt: dict[str, Any]) -> None:
    label = (receipt.get("labels") or [""])[0]
    should_label = "true" if receipt.get("kind") in {"lane", "codec"} else "false"
    lines = [
        f"result={receipt.get('result', '')}",
        f"kind={receipt.get('kind', '')}",
        f"label={label}",
        f"should_label={should_label}",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", required=True, help="markdown issue body file")
    parser.add_argument("--title-file", help="plain-text issue title file")
    parser.add_argument("--title", default="", help="issue title (short text only)")
    parser.add_argument(
        "--kind", choices=("auto", "lane", "codec"), default="auto", help="expected template"
    )
    parser.add_argument("--json", action="store_true", help="print one JSON receipt")
    parser.add_argument("--github-output", help="append workflow outputs to this file")
    parser.add_argument("--summary", help="append a markdown summary to this file")
    parser.add_argument(
        "--strict-fail",
        action="store_true",
        help="exit 2 when the result is invalid (workflow uses exit 0)",
    )
    args = parser.parse_args(argv)

    body_path = Path(args.body_file)
    try:
        raw_bytes = body_path.read_bytes()
    except OSError as error:
        print(f"cannot read issue body: {error}", file=sys.stderr)
        return 2
    body = raw_bytes.decode("utf-8", errors="replace")
    title = args.title
    if args.title_file:
        try:
            title = Path(args.title_file).read_text(encoding="utf-8", errors="replace").strip()
        except OSError as error:
            print(f"cannot read issue title: {error}", file=sys.stderr)
            return 2

    receipt = triage_issue(title, body, kind=args.kind, body_bytes=len(raw_bytes))
    if args.github_output:
        _write_github_output(Path(args.github_output), receipt)
    if args.summary:
        summary_path = Path(args.summary)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        with summary_path.open("a", encoding="utf-8") as handle:
            handle.write(markdown_summary(receipt))
    if args.json:
        print(json.dumps(receipt, indent=2, allow_nan=False))
    else:
        print(
            f"{receipt['kind']}: {receipt['result']} "
            f"({len(receipt['errors'])} error(s), {len(receipt['warnings'])} warning(s))"
        )
        for error in receipt["errors"]:
            print(f"error: {error}")
        for warning in receipt["warnings"]:
            print(f"warning: {warning}")
    if args.strict_fail and receipt["result"] == "invalid":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
