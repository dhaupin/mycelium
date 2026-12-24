#!/usr/bin/env python3
"""Record and check attested lane results as data-only JSON.

A result is recorded from the trusted verifier outputs:

* ``predicate.json`` - the signed reproduction predicate (schema
  ``mycelium-lane-attestation@1``) from ``scripts/verify_lane_issue.py``;
* ``submission.json`` - the canonical submission bytes that the predicate's
  ``subject.sha256`` names; and
* an attestation URL and id from ``actions/attest``.

The command never fetches a URL, runs a command, or imports submitted code. It
copies only bounded, finite JSON values into the public ledger and writes the
labs and web copies byte-identically. The committed ledger is data for the
/lanes and /ideas pages, not a promotion or a default-lane change.

Usage:
    python scripts/lane_evidence.py record \\
        --predicate /tmp/lane-verify/predicate.json \\
        --submission /tmp/lane-verify/submission.json \\
        --attestation-url https://github.com/dhaupin/mycelium/attestations/123 \\
        --attestation-id 123 \\
        --out labs/data/verified_lane_results.json \\
        --web-out web/public/data/verified_lane_results.json
    python scripts/lane_evidence.py check
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent

SCHEMA = "mycelium-verified-lane-results@1"
PREDICATE_SCHEMA = "mycelium-lane-attestation@1"
SUBMISSION_SCHEMA = "mycelium-lane-submission@1"
DEFAULT_LEDGER = ROOT / "labs/data/verified_lane_results.json"
DEFAULT_WEB_LEDGER = ROOT / "web/public/data/verified_lane_results.json"
MAX_INPUT_BYTES = 256 * 1024
MAX_RESULTS = 1000
DESCRIPTION = (
    "Attested lane results reproduced from validated issues by the trusted "
    "default-branch workflow and signed with Sigstore. Entries are data-only; "
    "each row links to its issue, trusted commit, and signed proof. A result "
    "does not promote a lane or change the default lane."
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")
SAFE_KEY = re.compile(r"^[a-z][a-z0-9_]*$")
HTTPS_URL = re.compile(r"^https://[^\s\x00-\x1f\x7f]{1,500}$")
TIMING_FIELDS = frozenset({"fit_ms", "encode_ms", "decode_ms", "search_ms"})
FORBIDDEN_METRIC_KEYS = frozenset(
    {"code", "command", "exec", "eval", "import", "imports", "module", "path", "script", "url"}
)
ENTRY_FIELDS = frozenset(
    {
        "issue",
        "lane_id",
        "spec_hash",
        "corpus_profile",
        "corpus_hash",
        "reproduced",
        "status",
        "mismatched_metrics",
        "submitted_metrics",
        "measured_metrics",
        "trusted_commit",
        "report_sha256",
        "attestation",
        "recorded_at",
    }
)
ISSUE_FIELDS = frozenset({"number", "title", "body_sha256", "updated_at"})
ATTESTATION_FIELDS = frozenset({"url", "id", "predicate_type"})
STATUSES = frozenset({"reproduced", "not_reproduced"})


class EvidenceError(ValueError):
    """Raised when an input or the committed ledger breaks the data contract."""


def _reject_constant(value: str) -> Any:
    raise EvidenceError(f"non-finite JSON number: {value}")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _loads_strict(text: str) -> Any:
    return json.loads(
        text,
        parse_constant=_reject_constant,
        object_pairs_hook=_no_duplicate_keys,
    )


def _read_json_bytes(path: Path, label: str) -> tuple[Any, bytes]:
    try:
        info = path.stat()
    except OSError as error:
        raise EvidenceError(f"cannot stat {label}: {error}") from error
    if not path.is_file():
        raise EvidenceError(f"{label} is not a regular file")
    if info.st_size > MAX_INPUT_BYTES:
        raise EvidenceError(f"{label} is larger than {MAX_INPUT_BYTES} bytes")
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise EvidenceError(f"cannot read {label}: {error}") from error
    if len(raw) > MAX_INPUT_BYTES:
        raise EvidenceError(f"{label} is larger than {MAX_INPUT_BYTES} bytes")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise EvidenceError(f"{label} is not valid UTF-8") from error
    try:
        return _loads_strict(text), raw
    except EvidenceError:
        raise
    except ValueError as error:
        raise EvidenceError(f"{label} is not valid JSON: {error}") from error


def _text(value: Any, field: str, *, limit: int = 200) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EvidenceError(f"{field} must be a non-empty string")
    if len(value) > limit:
        raise EvidenceError(f"{field} is longer than {limit} characters")
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise EvidenceError(f"{field} must not contain control characters")
    return value


def _sha(value: Any, field: str) -> str:
    text = _text(value, field, limit=128)
    if not HEX64.fullmatch(text):
        raise EvidenceError(f"{field} must be 64 lowercase hex characters")
    return text


def _commit(value: Any, field: str) -> str:
    text = _text(value, field, limit=64)
    if not HEX40.fullmatch(text):
        raise EvidenceError(f"{field} must be a 40-character lowercase git commit")
    return text


def _iso(value: Any, field: str) -> str:
    text = _text(value, field, limit=64)
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        datetime.fromisoformat(candidate)
    except ValueError as error:
        raise EvidenceError(f"{field} must be an ISO-8601 timestamp") from error
    return text


def _https_url(value: Any, field: str) -> str:
    text = _text(value, field, limit=500)
    if not HTTPS_URL.fullmatch(text):
        raise EvidenceError(f"{field} must be an https URL without whitespace")
    return text


def _clean_metrics(value: Any, field: str) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise EvidenceError(f"{field} must be an object")
    cleaned: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str) or not SAFE_KEY.fullmatch(key):
            raise EvidenceError(f"{field} has an invalid metric key")
        if key in TIMING_FIELDS:
            continue
        if key in FORBIDDEN_METRIC_KEYS:
            raise EvidenceError(f"{field} has forbidden data-only key {key!r}")
        if item is None or isinstance(item, (str, bool, int)):
            if isinstance(item, str) and len(item) > 200:
                raise EvidenceError(f"{field}.{key} is too long")
            cleaned[key] = item
        elif isinstance(item, float):
            if not math.isfinite(item):
                raise EvidenceError(f"{field}.{key} must be finite")
            cleaned[key] = item
        else:
            raise EvidenceError(f"{field}.{key} must be a scalar summary value")
    return cleaned


def _mismatch_list(value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 64:
        raise EvidenceError("predicate mismatched_metrics must be a small list")
    out: list[str] = []
    for index, item in enumerate(value):
        out.append(_text(item, f"predicate.mismatched_metrics[{index}]", limit=80))
    return out


def _issue_metadata(predicate: dict[str, Any]) -> dict[str, Any]:
    issue = predicate.get("issue")
    if not isinstance(issue, dict):
        raise EvidenceError("predicate issue must be an object")
    number = issue.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        raise EvidenceError("predicate issue.number must be a positive integer")
    title = _text(issue.get("title"), "predicate issue.title", limit=160)
    body_sha = issue.get("body_sha256")
    if body_sha is None:
        body_sha = predicate.get("issue_body_sha256")
    body_sha = _sha(body_sha, "predicate issue.body_sha256")
    updated_at = issue.get("updated_at")
    if updated_at is None:
        updated_at = predicate.get("issue_updated_at")
    updated_at = _iso(updated_at, "predicate issue.updated_at")
    return {
        "number": number,
        "title": title,
        "body_sha256": body_sha,
        "updated_at": updated_at,
    }


def _attestation_metadata(predicate: dict[str, Any]) -> str:
    predicate_type = predicate.get("predicateType")
    return _text(predicate_type, "predicate.predicateType", limit=300)


def build_entry(
    predicate: Any,
    submission_raw: bytes,
    *,
    attestation_url: Any,
    attestation_id: Any,
    recorded_at: str | None = None,
) -> dict[str, Any]:
    """Validate one predicate/submission pair as data and return a ledger row."""
    if not isinstance(predicate, dict):
        raise EvidenceError("predicate must be a JSON object")
    if predicate.get("schema") != PREDICATE_SCHEMA:
        raise EvidenceError(f"predicate schema must be {PREDICATE_SCHEMA}")
    issue = _issue_metadata(predicate)
    predicate_type = _attestation_metadata(predicate)
    subject = predicate.get("subject")
    if not isinstance(subject, dict):
        raise EvidenceError("predicate subject must be an object")
    report_sha256 = _sha(subject.get("sha256"), "predicate subject.sha256")
    actual_sha256 = hashlib.sha256(submission_raw).hexdigest()
    if actual_sha256 != report_sha256:
        raise EvidenceError(
            "submission bytes do not match predicate subject.sha256"
        )
    try:
        submission = _loads_strict(submission_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise EvidenceError(f"submission is not valid JSON: {error}") from error
    if not isinstance(submission, dict):
        raise EvidenceError("submission must be a JSON object")
    if submission.get("schema") != SUBMISSION_SCHEMA:
        raise EvidenceError(f"submission schema must be {SUBMISSION_SCHEMA}")

    reproduced = predicate.get("reproduced")
    if not isinstance(reproduced, bool):
        raise EvidenceError("predicate reproduced must be true or false")
    lane_id = _text(predicate.get("lane_id"), "predicate lane_id", limit=120)
    spec_hash = _sha(predicate.get("spec_hash"), "predicate spec_hash")
    corpus_profile = _text(
        predicate.get("corpus_profile"), "predicate corpus_profile", limit=64
    )
    corpus_hash = predicate.get("corpus_hash")
    corpus_hash = (
        _sha(corpus_hash, "predicate corpus_hash")
        if corpus_hash is not None
        else None
    )
    submitted_metrics = _clean_metrics(
        predicate.get("submitted_metrics"), "predicate submitted_metrics"
    )
    measured_metrics = _clean_metrics(
        predicate.get("measured_metrics"), "predicate measured_metrics"
    )
    mismatches = _mismatch_list(predicate.get("mismatched_metrics"))
    trusted_commit = _commit(predicate.get("trusted_commit"), "predicate trusted_commit")
    url = _https_url(attestation_url, "attestation_url")
    attestation_identifier = _text(attestation_id, "attestation_id", limit=200)
    recorded = (
        datetime.now(timezone.utc).isoformat()
        if recorded_at is None
        else _iso(recorded_at, "recorded_at")
    )
    return {
        "issue": issue,
        "lane_id": lane_id,
        "spec_hash": spec_hash,
        "corpus_profile": corpus_profile,
        "corpus_hash": corpus_hash,
        "reproduced": reproduced,
        "status": "reproduced" if reproduced else "not_reproduced",
        "mismatched_metrics": mismatches,
        "submitted_metrics": submitted_metrics,
        "measured_metrics": measured_metrics,
        "trusted_commit": trusted_commit,
        "report_sha256": report_sha256,
        "attestation": {
            "url": url,
            "id": attestation_identifier,
            "predicate_type": predicate_type,
        },
        "recorded_at": recorded,
    }


def empty_ledger() -> dict[str, Any]:
    return {"schema": SCHEMA, "description": DESCRIPTION, "results": []}


def validate_entry(entry: Any, index: int) -> list[str]:
    errors: list[str] = []
    where = f"results[{index}]"
    if not isinstance(entry, dict):
        return [f"{where} must be an object"]
    unknown = sorted(str(key) for key in entry if key not in ENTRY_FIELDS)
    if unknown:
        errors.append(f"{where} has unknown fields: {', '.join(unknown)}")
    missing = sorted(ENTRY_FIELDS - set(entry))
    if missing:
        errors.append(f"{where} missing fields: {', '.join(missing)}")
        return errors

    issue = entry.get("issue")
    if not isinstance(issue, dict):
        errors.append(f"{where}.issue must be an object")
    else:
        unknown_issue = sorted(str(key) for key in issue if key not in ISSUE_FIELDS)
        if unknown_issue:
            errors.append(f"{where}.issue has unknown fields: {', '.join(unknown_issue)}")
        number = issue.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
            errors.append(f"{where}.issue.number must be a positive integer")
        try:
            _text(issue.get("title"), f"{where}.issue.title", limit=160)
        except EvidenceError as error:
            errors.append(str(error))
        try:
            _sha(issue.get("body_sha256"), f"{where}.issue.body_sha256")
        except EvidenceError as error:
            errors.append(str(error))
        try:
            _iso(issue.get("updated_at"), f"{where}.issue.updated_at")
        except EvidenceError as error:
            errors.append(str(error))

    for field, limit in (("lane_id", 120), ("corpus_profile", 64)):
        try:
            _text(entry.get(field), f"{where}.{field}", limit=limit)
        except EvidenceError as error:
            errors.append(str(error))
    try:
        _sha(entry.get("spec_hash"), f"{where}.spec_hash")
    except EvidenceError as error:
        errors.append(str(error))
    corpus_hash = entry.get("corpus_hash")
    if corpus_hash is not None:
        try:
            _sha(corpus_hash, f"{where}.corpus_hash")
        except EvidenceError as error:
            errors.append(str(error))
    reproduced = entry.get("reproduced")
    if not isinstance(reproduced, bool):
        errors.append(f"{where}.reproduced must be a boolean")
    status = entry.get("status")
    if status not in STATUSES:
        errors.append(f"{where}.status must be one of {', '.join(sorted(STATUSES))}")
    elif isinstance(reproduced, bool) and status != (
        "reproduced" if reproduced else "not_reproduced"
    ):
        errors.append(f"{where}.status must match reproduced")
    try:
        mismatches = entry.get("mismatched_metrics")
        if not isinstance(mismatches, list) or len(mismatches) > 64:
            raise EvidenceError(f"{where}.mismatched_metrics must be a small list")
        for item_index, item in enumerate(mismatches):
            _text(item, f"{where}.mismatched_metrics[{item_index}]", limit=80)
    except EvidenceError as error:
        errors.append(str(error))
    for field in ("submitted_metrics", "measured_metrics"):
        try:
            metrics = _clean_metrics(entry.get(field), f"{where}.{field}")
            if metrics != entry.get(field):
                errors.append(f"{where}.{field} must not contain timing or forbidden fields")
        except EvidenceError as error:
            errors.append(str(error))
    try:
        _commit(entry.get("trusted_commit"), f"{where}.trusted_commit")
    except EvidenceError as error:
        errors.append(str(error))
    try:
        _sha(entry.get("report_sha256"), f"{where}.report_sha256")
    except EvidenceError as error:
        errors.append(str(error))

    attestation = entry.get("attestation")
    if not isinstance(attestation, dict):
        errors.append(f"{where}.attestation must be an object")
    else:
        unknown_attestation = sorted(
            str(key) for key in attestation if key not in ATTESTATION_FIELDS
        )
        if unknown_attestation:
            errors.append(
                f"{where}.attestation has unknown fields: {', '.join(unknown_attestation)}"
            )
        try:
            _https_url(attestation.get("url"), f"{where}.attestation.url")
        except EvidenceError as error:
            errors.append(str(error))
        try:
            _text(attestation.get("id"), f"{where}.attestation.id", limit=200)
        except EvidenceError as error:
            errors.append(str(error))
        try:
            _text(
                attestation.get("predicate_type"),
                f"{where}.attestation.predicate_type",
                limit=300,
            )
        except EvidenceError as error:
            errors.append(str(error))
    try:
        _iso(entry.get("recorded_at"), f"{where}.recorded_at")
    except EvidenceError as error:
        errors.append(str(error))
    return errors


def validate_ledger(payload: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(payload, dict):
        return ["ledger must be a JSON object"]
    expected = {"schema", "description", "results"}
    unknown = sorted(str(key) for key in payload if key not in expected)
    if unknown:
        errors.append(f"ledger has unknown fields: {', '.join(unknown)}")
    if payload.get("schema") != SCHEMA:
        errors.append(f"ledger schema must be {SCHEMA}")
    description = payload.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append("ledger description must be a non-empty string")
    results = payload.get("results")
    if not isinstance(results, list):
        errors.append("ledger results must be a list")
        return errors
    if len(results) > MAX_RESULTS:
        errors.append(f"ledger results has more than {MAX_RESULTS} entries")
    seen: set[tuple[int, str]] = set()
    keys: list[tuple[int, str]] = []
    for index, entry in enumerate(results):
        entry_errors = validate_entry(entry, index)
        errors.extend(entry_errors)
        if isinstance(entry, dict) and isinstance(entry.get("issue"), dict):
            number = entry["issue"].get("number")
            body_sha = entry["issue"].get("body_sha256")
            if isinstance(number, int) and not isinstance(number, bool) and isinstance(body_sha, str):
                key = (number, body_sha)
                if key in seen:
                    errors.append(f"results[{index}] duplicates issue {number} body {body_sha}")
                seen.add(key)
                keys.append(key)
    if keys != sorted(keys):
        errors.append("results must be sorted by issue number and body sha256")
    return errors


def _dumps(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            payload,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _atomic_write(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=path.parent
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp_name, 0o644)
        os.replace(temp_name, path)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise


def _load_ledger(path: Path) -> dict[str, Any]:
    if not path.exists():
        return empty_ledger()
    payload, _raw = _read_json_bytes(path, f"ledger {path}")
    errors = validate_ledger(payload)
    if errors:
        raise EvidenceError("; ".join(errors))
    return payload


def _safe_label(path: Path) -> str:
    try:
        return path.resolve().relative_to(Path.cwd().resolve()).as_posix()
    except (OSError, ValueError):
        return path.name


def record_result(
    predicate_path: Path,
    submission_path: Path,
    *,
    attestation_url: str,
    attestation_id: str,
    out_path: Path = DEFAULT_LEDGER,
    web_out: Path | None = DEFAULT_WEB_LEDGER,
    recorded_at: str | None = None,
) -> dict[str, Any]:
    predicate, _predicate_raw = _read_json_bytes(predicate_path, "predicate")
    _submission, submission_raw = _read_json_bytes(submission_path, "submission")
    entry = build_entry(
        predicate,
        submission_raw,
        attestation_url=attestation_url,
        attestation_id=attestation_id,
        recorded_at=recorded_at,
    )
    ledger = _load_ledger(out_path)
    results = list(ledger["results"])
    key = (entry["issue"]["number"], entry["issue"]["body_sha256"])
    counts = {"added": 0, "updated": 0, "duplicates": 0}
    found_index = None
    for index, existing in enumerate(results):
        existing_key = (
            existing["issue"]["number"],
            existing["issue"]["body_sha256"],
        )
        if existing_key == key:
            found_index = index
            break
    if found_index is None:
        results.append(entry)
        counts["added"] = 1
    else:
        existing = results[found_index]
        if (
            existing.get("attestation") == entry["attestation"]
            and existing.get("report_sha256") == entry["report_sha256"]
            and existing.get("reproduced") == entry["reproduced"]
            and existing.get("measured_metrics") == entry["measured_metrics"]
        ):
            counts["duplicates"] = 1
            entry = existing
        else:
            results[found_index] = entry
            counts["updated"] = 1
    results.sort(key=lambda item: (item["issue"]["number"], item["issue"]["body_sha256"]))
    updated = {
        "schema": SCHEMA,
        "description": DESCRIPTION,
        "results": results,
    }
    errors = validate_ledger(updated)
    if errors:
        raise EvidenceError("; ".join(errors))
    payload = _dumps(updated)
    _atomic_write(out_path, payload)
    if web_out is not None:
        _atomic_write(web_out, payload)
    return {
        "schema": SCHEMA,
        "recorded": True,
        "counts": counts,
        "results": len(results),
        "out": _safe_label(out_path),
        "web_out": _safe_label(web_out) if web_out is not None else None,
        "entry": entry,
    }


def check_ledger_files(
    ledger_path: Path = DEFAULT_LEDGER,
    web_out: Path | None = DEFAULT_WEB_LEDGER,
) -> dict[str, Any]:
    errors: list[str] = []
    try:
        payload, _raw = _read_json_bytes(ledger_path, f"ledger {ledger_path}")
        errors.extend(validate_ledger(payload))
    except EvidenceError as error:
        payload = {}
        errors.append(str(error))
    if web_out is not None:
        try:
            ledger_raw = ledger_path.read_bytes()
            web_raw = web_out.read_bytes()
            if web_raw != ledger_raw:
                errors.append("web ledger is not byte-identical to the labs ledger")
        except OSError as error:
            errors.append(f"cannot compare web ledger {web_out}: {error}")
    return {
        "schema": SCHEMA,
        "valid": not errors,
        "ledger": _safe_label(ledger_path),
        "web_out": _safe_label(web_out) if web_out is not None else None,
        "results": len(payload.get("results", [])) if isinstance(payload, dict) else 0,
        "errors": errors,
    }


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))


def cmd_record(args: argparse.Namespace) -> int:
    try:
        report = record_result(
            args.predicate,
            args.submission,
            attestation_url=args.attestation_url,
            attestation_id=args.attestation_id,
            out_path=args.out,
            web_out=None if args.no_web else args.web_out,
            recorded_at=args.recorded_at,
        )
    except EvidenceError as error:
        print(f"lane evidence: {error}", file=sys.stderr)
        return 2
    _print_json(report)
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    report = check_ledger_files(
        args.ledger,
        None if args.no_web else args.web_out,
    )
    _print_json(report)
    return 0 if report["valid"] else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser(
        "record",
        help="record one attested predicate and submission pair",
    )
    record.add_argument("--predicate", type=Path, required=True)
    record.add_argument("--submission", type=Path, required=True)
    record.add_argument("--attestation-url", required=True)
    record.add_argument("--attestation-id", required=True)
    record.add_argument("--recorded-at", default=None)
    record.add_argument("--out", type=Path, default=DEFAULT_LEDGER)
    record.add_argument("--web-out", type=Path, default=DEFAULT_WEB_LEDGER)
    record.add_argument("--no-web", action="store_true")
    record.set_defaults(handler=cmd_record)

    check = subparsers.add_parser(
        "check",
        help="validate the committed ledger and its web copy",
    )
    check.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    check.add_argument("--web-out", type=Path, default=DEFAULT_WEB_LEDGER)
    check.add_argument("--no-web", action="store_true")
    check.set_defaults(handler=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.handler(args)


if __name__ == "__main__":
    raise SystemExit(main())
