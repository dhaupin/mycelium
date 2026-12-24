#!/usr/bin/env python3
"""Reproduce a validated lane-result issue with trusted code and build attestation inputs.

This script is the trusted-runner half of the lane-result attestation. It reads an
issues event as data, takes the fenced ``mycelium-lane-submission@1`` JSON, and
recomputes the metrics with the checkout's own ``mycelium.lane_lab.verify_submission``.
It never checks out a submitted commit, never runs the JSON ``command`` field, never
imports anything named by the issue, and never fetches a URL.

Outputs (under ``--out-dir``):

* ``submission.json`` - canonical submission JSON; the attestation subject.
* ``predicate.json`` - reproduction outcome, report digest, issue snapshot
  digest and update time, trusted commit, runner, and compared metrics; the
  attestation predicate.
* ``comment.md`` - a safe markdown summary for the issue comment, including a
  hidden marker tied to the issue body digest and report digest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import validate_issue  # noqa: E402
from mycelium import __version__  # noqa: E402
from mycelium.lane_lab import HARNESS_VERSION  # noqa: E402
from mycelium.lane_lab import SCHEMA as LANE_SCHEMA  # noqa: E402
from mycelium.lane_lab import verify_submission  # noqa: E402

PREDICATE_TYPE = "https://mycelium.creadev.org/attestations/lane-reproduction/v1"
PREDICATE_SCHEMA = "mycelium-lane-attestation@1"
TIMING_FIELDS = ("fit_ms", "encode_ms", "decode_ms", "search_ms")
COMPARED_FIELDS = (
    "bytes_per_code",
    "mse",
    "self_hit",
    "recall_at_10",
    "query_count",
    "split_count",
    "candidates_scanned",
    "bytes_read",
    "mse_std",
    "mse_ci95_low",
    "mse_ci95_high",
    "self_hit_std",
    "self_hit_ci95_low",
    "self_hit_ci95_high",
    "recall_at_10_std",
    "recall_at_10_ci95_low",
    "recall_at_10_ci95_high",
)


def _plain(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    try:
        return float(value)
    except Exception:
        return str(value)


def _safe_text(value, limit: int = 120) -> str:
    text = str(value).replace("`", "'").replace("\n", " ").replace("\r", " ")
    return text[:limit]


def _fmt_metric(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return format(value, ".8g")
    return _safe_text(value, 80).replace("|", "\\|")


def extract_submission(body: str) -> dict:
    """Return the first fenced lane submission object from an issue body."""
    cleaned = validate_issue.HTML_COMMENT.sub("", body)
    candidates, _parse_errors, _blocks = validate_issue.extract_json_candidates(cleaned)
    for candidate in candidates:
        if isinstance(candidate, dict) and candidate.get("schema") == LANE_SCHEMA:
            return candidate
    raise ValueError(f"issue has no fenced {LANE_SCHEMA} JSON block")


def runner_info(trusted_commit: str, runner_label: str | None = None) -> dict:
    return {
        "name": runner_label or os.environ.get("RUNNER_NAME") or "local",
        "os": os.environ.get("RUNNER_OS") or platform.system(),
        "arch": os.environ.get("RUNNER_ARCH") or platform.machine(),
        "workflow": os.environ.get("GITHUB_WORKFLOW") or "local",
        "run_id": os.environ.get("GITHUB_RUN_ID"),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
        "trusted_commit": trusted_commit,
    }


def load_issue_event(path: Path | str) -> tuple[str, str, int | None, str | None]:
    """Read an issues event as data; return title, raw body, number, updated_at."""
    try:
        raw = Path(path).read_bytes()
    except OSError as error:
        raise ValueError(f"cannot read event file: {error}") from error
    if len(raw) > validate_issue.MAX_EVENT_BYTES:
        raise ValueError(f"event file exceeds {validate_issue.MAX_EVENT_BYTES} bytes")
    try:
        event = validate_issue.parse_strict_json(raw.decode("utf-8"))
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
    updated_value = issue.get("updated_at")
    updated_at = (
        updated_value.strip()
        if isinstance(updated_value, str) and updated_value.strip()
        else None
    )
    return title, body, issue_number, updated_at


def comment_marker(body_sha256: str, report_sha256: str) -> str:
    """Return the hidden marker tying one outcome comment to one issue snapshot."""
    return (
        "<!-- mycelium-lane-attestation:"
        f"body={body_sha256}:report={report_sha256} -->"
    )


def _comment_markdown(
    *,
    issue_number: int | None,
    lane_id: str,
    profile: str,
    body_sha256: str,
    updated_at: str | None,
    report_sha256: str,
    trusted_commit: str,
    runner_label: str,
    reproduced: bool,
    mismatches: list,
    submitted: dict,
    measured: dict,
    marker: str,
) -> str:
    lines = [
        "## Lane result reproduction",
        "",
        f"- **Lane:** `{_safe_text(lane_id)}`" if lane_id else "- **Lane:** n/a",
        f"- **Profile:** `{_safe_text(profile)}`" if profile else "- **Profile:** n/a",
        f"- **Issue body sha256:** `{body_sha256}`",
        "- **Issue updated at:** "
        + (f"`{_safe_text(updated_at, 64)}`" if updated_at else "n/a"),
        f"- **Submitted report sha256:** `{report_sha256}`",
        f"- **Trusted commit:** `{_safe_text(trusted_commit, 64)}`",
        f"- **Runner:** {_safe_text(runner_label)}",
        f"- **Reproduced:** {'**yes**' if reproduced else '**no**'}",
        "- **Mismatched metrics:** "
        + (", ".join(_safe_text(item, 64) for item in mismatches) or "none"),
        "",
    ]
    keys = [
        key
        for key in COMPARED_FIELDS
        if key in submitted or key in measured
    ]
    if keys:
        lines.extend(
            [
                "| Metric | Submitted | Reproduced |",
                "| --- | --- | --- |",
            ]
        )
        for key in keys:
            lines.append(
                f"| {key} | {_fmt_metric(submitted.get(key))} | "
                f"{_fmt_metric(measured.get(key))} |"
            )
        lines.append("")
    lines.extend(
        [
            "The runner used the trusted default-branch checkout, rebuilt the frozen",
            "corpus, and recomputed metrics with `mycelium.lane_lab.verify_submission`.",
            "It did not run the issue's `command` field, import submitted code, fetch a URL,",
            "or check out a submitted commit. Timing fields are excluded.",
            "",
            marker,
            "",
        ]
    )
    return "\n".join(lines)


def verify_event(
    event_path: Path | str,
    out_dir: Path | str,
    *,
    trusted_commit: str | None = None,
    runner_label: str | None = None,
) -> dict:
    """Reproduce one lane-result issue and write the attestation inputs."""
    title, body, issue_number, updated_at = load_issue_event(event_path)
    if issue_number is None:
        raise ValueError("event file needs a numeric issue number")
    body_sha256 = hashlib.sha256(body.encode("utf-8")).hexdigest()
    triage = validate_issue.triage_issue(title, body, kind="lane")
    if triage.get("result") != "valid":
        detail = "; ".join(str(item) for item in (triage.get("errors") or [])[:3])
        raise ValueError(f"issue JSON is not a valid lane submission: {detail}")
    submission = extract_submission(body)
    receipt = verify_submission(submission)
    if not receipt.get("valid"):
        detail = "; ".join(str(item) for item in (receipt.get("errors") or [])[:3])
        raise ValueError(f"submission cannot be verified: {detail}")
    checks = receipt.get("checks") or {}
    reproduced = receipt.get("status") == "reproduced" and bool(
        checks.get("reproduced_metrics")
    )
    mismatches = [str(item) for item in (checks.get("mismatched_metrics") or [])]
    measured = {
        key: _plain(value)
        for key, value in (checks.get("measured_metrics") or {}).items()
        if key in COMPARED_FIELDS
    }
    submitted = {
        key: _plain(value)
        for key, value in sorted((submission.get("metrics") or {}).items())
        if key in COMPARED_FIELDS
    }
    commit = trusted_commit or os.environ.get("GITHUB_SHA") or "unknown"
    runner = runner_info(commit, runner_label)
    report_text = (
        json.dumps(submission, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
        + "\n"
    )
    report_bytes = report_text.encode("utf-8")
    report_sha256 = hashlib.sha256(report_bytes).hexdigest()
    marker = comment_marker(body_sha256, report_sha256)
    lane_id = str(checks.get("lane_id") or "")
    profile = str(receipt.get("corpus_profile") or "")
    predicate = {
        "schema": PREDICATE_SCHEMA,
        "predicateType": PREDICATE_TYPE,
        "issue": {
            "number": issue_number,
            "title": _safe_text(title, 160),
            "body_sha256": body_sha256,
            "updated_at": updated_at,
        },
        "subject": {"name": "lane-submission.json", "sha256": report_sha256},
        "lane_id": lane_id or None,
        "spec_hash": checks.get("spec_hash"),
        "corpus_profile": profile or None,
        "corpus_hash": receipt.get("corpus_hash"),
        "harness_version": HARNESS_VERSION,
        "code_version": __version__,
        "trusted_commit": commit,
        "runner": runner,
        "reproduced": reproduced,
        "status": receipt.get("status"),
        "mismatched_metrics": mismatches,
        "submitted_metrics": submitted,
        "measured_metrics": measured,
        "timing_fields_excluded": list(TIMING_FIELDS),
        "tolerance": {
            "bytes_per_code": "exact",
            "mse": "rel 1e-4 or abs 1e-8",
            "self_hit": "abs 1e-4",
            "recall_at_10": "abs 1e-4",
        },
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    submission_path = destination / "submission.json"
    predicate_path = destination / "predicate.json"
    comment_path = destination / "comment.md"
    submission_path.write_bytes(report_bytes)
    predicate_path.write_text(
        json.dumps(predicate, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    comment = _comment_markdown(
        issue_number=issue_number,
        lane_id=lane_id,
        profile=profile,
        body_sha256=body_sha256,
        updated_at=updated_at,
        report_sha256=report_sha256,
        trusted_commit=commit,
        runner_label=str(runner["name"]),
        reproduced=reproduced,
        mismatches=mismatches,
        submitted=submitted,
        measured=measured,
        marker=marker,
    )
    comment_path.write_text(comment, encoding="utf-8")
    return {
        "issue_number": issue_number,
        "lane_id": lane_id or None,
        "corpus_profile": profile or None,
        "reproduced": reproduced,
        "report_sha256": report_sha256,
        "body_sha256": body_sha256,
        "updated_at": updated_at,
        "comment_marker": marker,
        "submission_path": str(submission_path),
        "predicate_path": str(predicate_path),
        "comment_path": str(comment_path),
        "comment": comment,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event-file", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--trusted-commit", default=None)
    parser.add_argument("--runner", default=None)
    parser.add_argument("--github-output", type=Path, default=None)
    parser.add_argument("--summary", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        result = verify_event(
            args.event_file,
            args.out_dir,
            trusted_commit=args.trusted_commit,
            runner_label=args.runner,
        )
    except (OSError, ValueError) as error:
        print(f"verify lane issue: {error}", file=sys.stderr)
        return 2
    if args.github_output is not None:
        args.github_output.parent.mkdir(parents=True, exist_ok=True)
        with args.github_output.open("a", encoding="utf-8") as handle:
            handle.write(
                "\n".join(
                    [
                        f"reproduced={'true' if result['reproduced'] else 'false'}",
                        f"lane_id={result['lane_id'] or ''}",
                        f"report_sha256={result['report_sha256']}",
                        f"body_sha256={result['body_sha256']}",
                        f"comment_marker={result['comment_marker']}",
                    ]
                )
                + "\n"
            )
    if args.summary is not None:
        args.summary.parent.mkdir(parents=True, exist_ok=True)
        with args.summary.open("a", encoding="utf-8") as handle:
            handle.write(result["comment"] + "\n")
    print(
        json.dumps(
            {
                "schema": PREDICATE_SCHEMA,
                "issue": result["issue_number"],
                "lane_id": result["lane_id"],
                "corpus_profile": result["corpus_profile"],
                "reproduced": result["reproduced"],
                "report_sha256": result["report_sha256"],
                "body_sha256": result["body_sha256"],
                "issue_updated_at": result["updated_at"],
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
