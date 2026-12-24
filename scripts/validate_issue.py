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
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TRIAGE_SCHEMA = "mycelium-issue-triage@1"
LANE_SCHEMA = "mycelium-lane-submission@1"
CODEC_SCHEMA = "mycelium-algo-submission@1"
NEGATIVE_SCHEMA = "mycelium-codec-negative-result@1"
KNOWN_SCHEMAS = {
    LANE_SCHEMA: "lane",
    CODEC_SCHEMA: "codec",
    NEGATIVE_SCHEMA: "negative",
}
MAX_BODY_BYTES = 256 * 1024
MAX_BLOCK_BYTES = 32 * 1024
MAX_EVENT_BYTES = 4 * 1024 * 1024
MAX_BLOCKS = 8

LABELS = {
    "valid": "submission-valid",
    "invalid": "submission-invalid",
    "needs-json": "submission-needs-json",
}
NEGATIVE_VALID_LABEL = "negative-result"
LABEL_ALLOWLIST = frozenset(
    {*LABELS.values(), NEGATIVE_VALID_LABEL}
)

NEGATIVE_VERDICTS = frozenset(
    {"rejected-measured", "rejected-no-go", "reverted", "deferred"}
)
NEGATIVE_FIELDS = frozenset(
    {
        "schema",
        "id",
        "title",
        "hypothesis",
        "verdict",
        "summary",
        "reason",
        "evidence",
        "sources",
        "tags",
        "control",
        "date",
    }
)
NEGATIVE_CONTROL_FIELDS = frozenset({"lane_id", "profile", "matched", "evidence"})
NEGATIVE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
NEGATIVE_TAG = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
NEGATIVE_LANE_ID = re.compile(r"^[a-z0-9][a-z0-9.<>=_-]{2,119}$")
NEGATIVE_PROFILE = re.compile(r"^[a-z0-9][a-z0-9-]{1,31}$")
SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TEMPLATE_STRINGS = frozenset(
    {
        "...",
        "…",
        "family.name",
        "registered-codec-id",
        "<lane-id>",
        "<name>",
        "<family>.<name>",
        "<short-id>",
        "short-id",
        "<verdict>",
    }
)

JSON_FENCE = re.compile(r"```json[ \t]*\r?\n(.*?)```", re.IGNORECASE | re.DOTALL)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
RAW_PLACEHOLDER = re.compile(r"^\{\s*\.\.\.\s*\}$")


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
    for key in ("id", "codec_id", "description", "spec_hash", "verdict"):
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
    if schema == NEGATIVE_SCHEMA and (
        data.get("id") in TEMPLATE_STRINGS
        or data.get("verdict") in TEMPLATE_STRINGS
        or not isinstance(data.get("verdict"), str)
    ):
        return True
    return False


def extract_json_candidates(body: str) -> tuple[list[dict[str, Any]], list[str], int]:
    """Return parsed objects, parse errors, and the raw fenced block count."""
    blocks = strip_placeholder_blocks(body)
    candidates: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, raw in enumerate(blocks[:MAX_BLOCKS], start=1):
        if len(raw.encode("utf-8")) > MAX_BLOCK_BYTES:
            errors.append(
                f"JSON block {index}: exceeds {MAX_BLOCK_BYTES} bytes"
            )
            continue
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
    if lowered_title.startswith("negative result"):
        return "negative"
    if re.search(r"^#{2,3}\s*result json\s*$", body, re.IGNORECASE | re.MULTILINE):
        return "lane"
    if re.search(
        r"^#{2,3}\s*data-only proposal json\s*$", body, re.IGNORECASE | re.MULTILINE
    ):
        return "codec"
    if re.search(
        r"^#{2,3}\s*negative result json\s*$", body, re.IGNORECASE | re.MULTILINE
    ):
        return "negative"
    schemas = {
        data.get("schema") for data in candidates if isinstance(data.get("schema"), str)
    }
    if LANE_SCHEMA in schemas and CODEC_SCHEMA not in schemas and NEGATIVE_SCHEMA not in schemas:
        return "lane"
    if CODEC_SCHEMA in schemas and LANE_SCHEMA not in schemas and NEGATIVE_SCHEMA not in schemas:
        return "codec"
    if NEGATIVE_SCHEMA in schemas and LANE_SCHEMA not in schemas and CODEC_SCHEMA not in schemas:
        return "negative"
    if LANE_SCHEMA in body and CODEC_SCHEMA not in body and NEGATIVE_SCHEMA not in body:
        return "lane"
    if CODEC_SCHEMA in body and LANE_SCHEMA not in body and NEGATIVE_SCHEMA not in body:
        return "codec"
    if NEGATIVE_SCHEMA in body and LANE_SCHEMA not in body and CODEC_SCHEMA not in body:
        return "negative"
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


def _negative_text_errors(
    data: dict[str, Any], field: str, *, max_length: int
) -> list[str]:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        return [f"negative result field {field} must be a non-empty string"]
    errors: list[str] = []
    if len(value) > max_length:
        errors.append(
            f"negative result field {field} is longer than {max_length} characters"
        )
    if any(ord(char) < 32 and char not in "\n\r\t" for char in value):
        errors.append(f"negative result field {field} contains control characters")
    return errors


def _safe_repo_path(value: Any) -> tuple[str | None, str | None]:
    """Return (normalized path, error) for a safe repo-relative citation path."""
    if not isinstance(value, str) or not value.strip():
        return None, "must be a non-empty string"
    if len(value) > 200:
        return None, "is longer than 200 characters"
    if any(char.isspace() or ord(char) < 32 for char in value):
        return None, "must not contain whitespace or control characters"
    if "://" in value or value.startswith("/") or "\\" in value:
        return None, "must be a repo-relative path, not a URL or absolute path"
    parts = value.split("/")
    if any(not part or part in {".", ".."} for part in parts):
        return None, "must not contain empty, dot, or parent segments"
    if any(not SAFE_PATH_SEGMENT.match(part) for part in parts):
        return None, "contains unsupported path characters"
    try:
        resolved = (ROOT / value).resolve()
        resolved.relative_to(ROOT.resolve())
    except (OSError, ValueError):
        return None, "must stay inside the repository"
    return value, None


def validate_negative(
    data: dict[str, Any],
) -> tuple[list[str], list[str], dict[str, Any]]:
    """Validate a data-only negative-result entry; never read or fetch values."""
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    if not isinstance(data, dict):
        return ["negative result must be a JSON object"], warnings, checks
    unknown = sorted(str(key) for key in data if key not in NEGATIVE_FIELDS)
    if unknown:
        errors.append(
            f"negative result has unknown fields: {', '.join(unknown)}"
        )
    if data.get("schema") != NEGATIVE_SCHEMA:
        errors.append(f"negative result schema must be {NEGATIVE_SCHEMA}")

    for field, limit in (
        ("title", 160),
        ("hypothesis", 1000),
        ("summary", 2000),
        ("reason", 2000),
    ):
        errors.extend(_negative_text_errors(data, field, max_length=limit))

    entry_id = data.get("id")
    if not isinstance(entry_id, str) or not NEGATIVE_ID.match(entry_id):
        errors.append(
            "negative result id must be a lower-case hyphenated slug (2-64 chars)"
        )
    verdict = data.get("verdict")
    if verdict not in NEGATIVE_VERDICTS:
        errors.append(
            "negative result verdict must be one of: "
            + ", ".join(sorted(NEGATIVE_VERDICTS))
        )

    for field, minimum, maximum in (
        ("evidence", 1, 8),
        ("sources", 1, 16),
    ):
        values = data.get(field)
        if not isinstance(values, list):
            errors.append(f"negative result field {field} must be a list of paths")
            continue
        if not minimum <= len(values) <= maximum:
            errors.append(
                f"negative result field {field} must have {minimum}-{maximum} entries"
            )
        seen: set[str] = set()
        missing: list[str] = []
        for index, item in enumerate(values):
            path, problem = _safe_repo_path(item)
            if problem is not None:
                errors.append(f"negative result {field}[{index}] {problem}")
                continue
            assert path is not None
            if path in seen:
                errors.append(f"negative result {field} contains duplicate path {path}")
                continue
            seen.add(path)
            if not (ROOT / path).is_file():
                missing.append(path)
        if missing:
            warnings.append(
                f"negative result {field} cites paths not found in this checkout: "
                + ", ".join(missing[:4])
            )
        checks[f"{field}_count"] = len(values)

    tags = data.get("tags")
    if not isinstance(tags, list):
        errors.append("negative result field tags must be a list of strings")
    else:
        if not 1 <= len(tags) <= 12:
            errors.append("negative result field tags must have 1-12 entries")
        for index, tag in enumerate(tags):
            if not isinstance(tag, str) or not NEGATIVE_TAG.match(tag):
                errors.append(
                    f"negative result tags[{index}] must be a lower-case tag"
                )
        checks["tag_count"] = len(tags)

    control = data.get("control")
    if not isinstance(control, dict):
        errors.append(
            "negative result field control must be an object with lane_id, "
            "profile, and matched"
        )
    else:
        unknown_control = sorted(
            str(key) for key in control if key not in NEGATIVE_CONTROL_FIELDS
        )
        if unknown_control:
            errors.append(
                "negative result control has unknown fields: "
                + ", ".join(unknown_control)
            )
        control_lane = control.get("lane_id")
        if not isinstance(control_lane, str) or not NEGATIVE_LANE_ID.match(control_lane):
            errors.append(
                "negative result control.lane_id must be a lane id such as "
                "e8.v1.d64.b8.q6.r5"
            )
        control_profile = control.get("profile")
        if not isinstance(control_profile, str) or not NEGATIVE_PROFILE.match(
            control_profile
        ):
            errors.append(
                "negative result control.profile must be a lower-case profile name"
            )
        control_matched = control.get("matched")
        if not isinstance(control_matched, bool):
            errors.append("negative result control.matched must be true or false")
        elif control_matched is not True:
            errors.append(
                "negative result control.matched must be true; a sweep whose control "
                "drifted is not admissible negative evidence until it is re-run"
            )
        control_evidence = control.get("evidence")
        if control_evidence is not None:
            path, problem = _safe_repo_path(control_evidence)
            if problem is not None:
                errors.append(f"negative result control.evidence {problem}")
            elif not (ROOT / path).is_file():
                warnings.append(
                    "negative result control.evidence cites a path not found in this "
                    f"checkout: {path}"
                )
        checks["control_lane"] = (
            control_lane if isinstance(control_lane, str) else None
        )
        checks["control_matched"] = (
            control_matched if isinstance(control_matched, bool) else None
        )

    if "date" in data:
        value = data.get("date")
        if not isinstance(value, str) or not ISO_DATE.match(value):
            errors.append("negative result date must be YYYY-MM-DD")
        else:
            try:
                date.fromisoformat(value)
            except ValueError:
                errors.append("negative result date is not a valid calendar date")
    checks["negative_id"] = entry_id if isinstance(entry_id, str) else None
    checks["verdict"] = verdict if isinstance(verdict, str) else None
    return errors, warnings, checks


def triage_issue(
    title: str,
    body: str,
    *,
    kind: str = "auto",
    body_bytes: int | None = None,
) -> dict[str, Any]:
    if kind not in {"auto", "lane", "codec", "negative"}:
        raise ValueError("kind must be auto, lane, codec, or negative")
    size = len(body.encode("utf-8")) if body_bytes is None else body_bytes
    if size > MAX_BODY_BYTES:
        result = "invalid"
        detected = kind if kind in {"lane", "codec", "negative"} else "unknown"
        return _receipt(detected, result, [f"issue body exceeds {MAX_BODY_BYTES} bytes"], [], {})

    body = HTML_COMMENT.sub("", body)
    candidates, parse_errors, block_count = extract_json_candidates(body)
    marker = detect_kind(title, body, candidates)
    detected = kind if kind in {"lane", "codec", "negative"} else marker
    if detected == "unknown":
        if candidates or parse_errors:
            detected = marker
        elif marker == "unknown":
            return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})
    if detected == "unknown":
        return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})
    if detected not in {"lane", "codec", "negative"}:
        return _receipt("unknown", "not-submission", [], [], {"blocks": block_count})

    expected_schema = {
        "lane": LANE_SCHEMA,
        "codec": CODEC_SCHEMA,
        "negative": NEGATIVE_SCHEMA,
    }[detected]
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
    elif detected == "codec":
        errors, codec_warnings, codec_checks = validate_codec(selected)
        warnings.extend(codec_warnings)
        checks.update(codec_checks)
    else:
        errors, negative_warnings, negative_checks = validate_negative(selected)
        warnings.extend(negative_warnings)
        checks.update(negative_checks)
    result = "valid" if not errors else "invalid"
    return _receipt(detected, result, errors, warnings, checks)


def _labels_for(kind: str, result: str) -> list[str]:
    if kind not in {"lane", "codec", "negative"} or not result:
        return []
    if kind == "negative" and result == "valid":
        return [NEGATIVE_VALID_LABEL]
    label = LABELS.get(result, "")
    return [label] if label else []


def _receipt(
    kind: str,
    result: str,
    errors: list[str],
    warnings: list[str],
    checks: dict[str, Any],
) -> dict[str, Any]:
    labels = _labels_for(kind, result)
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


def _write_github_output(
    path: Path, receipt: dict[str, Any], *, issue_number: int | None = None
) -> None:
    label = (receipt.get("labels") or [""])[0]
    should_label = (
        "true" if receipt.get("kind") in {"lane", "codec", "negative"} else "false"
    )
    lines = [
        f"result={receipt.get('result', '')}",
        f"kind={receipt.get('kind', '')}",
        f"label={label}",
        f"should_label={should_label}",
    ]
    if issue_number is not None:
        lines.append(f"issue_number={issue_number}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def load_event_file(path_value: str) -> tuple[str, str, int | None]:
    """Read a GitHub issues event payload as data; return title, body, number."""
    path = Path(path_value)
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise ValueError(f"cannot read event file: {error}") from error
    if len(raw) > MAX_EVENT_BYTES:
        raise ValueError(f"event file exceeds {MAX_EVENT_BYTES} bytes")
    try:
        event = parse_strict_json(raw.decode("utf-8"))
    except Exception as error:
        raise ValueError(f"event file is not strict JSON: {error}") from error
    if not isinstance(event, dict) or not isinstance(event.get("issue"), dict):
        raise ValueError("event file must contain an issue object")
    issue = event["issue"]
    title_value = issue.get("title")
    body_value = issue.get("body")
    title = title_value if isinstance(title_value, str) else ""
    body = body_value if isinstance(body_value, str) else ""
    number = issue.get("number")
    issue_number = (
        number if isinstance(number, int) and not isinstance(number, bool) else None
    )
    return title, body, issue_number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--body-file", help="markdown issue body file")
    source.add_argument("--event-file", help="GitHub issues event JSON file")
    parser.add_argument("--title-file", help="plain-text issue title file")
    parser.add_argument("--title", default="", help="issue title (short text only)")
    parser.add_argument(
        "--kind",
        choices=("auto", "lane", "codec", "negative"),
        default="auto",
        help="expected template",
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

    issue_number: int | None = None
    if args.event_file:
        try:
            title, body, issue_number = load_event_file(args.event_file)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2
        body_bytes = len(body.encode("utf-8"))
    else:
        body_path = Path(args.body_file)
        try:
            raw_bytes = body_path.read_bytes()
        except OSError as error:
            print(f"cannot read issue body: {error}", file=sys.stderr)
            return 2
        body = raw_bytes.decode("utf-8", errors="replace")
        body_bytes = len(raw_bytes)
        title = args.title
    if args.title_file:
        try:
            title = Path(args.title_file).read_text(encoding="utf-8", errors="replace").strip()
        except OSError as error:
            print(f"cannot read issue title: {error}", file=sys.stderr)
            return 2
    elif args.event_file and args.title:
        title = args.title

    receipt = triage_issue(title, body, kind=args.kind, body_bytes=body_bytes)
    if args.github_output:
        _write_github_output(
            Path(args.github_output), receipt, issue_number=issue_number
        )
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
