"""Tests for the safe issue JSON validation and triage path."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "validate_issue.py"
LANE_EXAMPLE = json.loads(
    (ROOT / "labs/data/lane_submission_example.json").read_text(encoding="utf-8")
)
CODEC_EXAMPLE = json.loads(
    (ROOT / "labs/data/algo_submission_example.json").read_text(encoding="utf-8")
)


def _fence(payload: object) -> str:
    return "```json\n" + json.dumps(payload, indent=2) + "\n```\n"


def _run(tmp_path, body, *, title="", extra_args=(), body_bytes=None):
    body_path = tmp_path / "issue.md"
    if body_bytes is not None:
        body_path.write_bytes(body_bytes)
    else:
        body_path.write_text(body, encoding="utf-8")
    title_path = tmp_path / "title.txt"
    title_path.write_text(title, encoding="utf-8")
    output_path = tmp_path / "github-output.txt"
    summary_path = tmp_path / "summary.md"
    command = [
        sys.executable,
        str(SCRIPT),
        "--body-file",
        str(body_path),
        "--title-file",
        str(title_path),
        "--json",
        "--github-output",
        str(output_path),
        "--summary",
        str(summary_path),
        *extra_args,
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    receipt = json.loads(completed.stdout)
    outputs = {}
    if output_path.exists():
        for line in output_path.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                outputs[key] = value
    return completed, receipt, outputs, summary_path


def test_valid_lane_result_issue_passes(tmp_path):
    body = "## Result JSON\n\n" + _fence(LANE_EXAMPLE)
    completed, receipt, outputs, summary = _run(
        tmp_path, body, title="Lane result: d4.v1.d64.b4.q2"
    )
    assert completed.returncode == 0
    assert receipt["schema"] == "mycelium-issue-triage@1"
    assert receipt["kind"] == "lane"
    assert receipt["result"] == "valid"
    assert receipt["ok"] is True
    assert receipt["labels"] == ["submission-valid"]
    assert receipt["errors"] == []
    assert outputs["result"] == "valid"
    assert outputs["label"] == "submission-valid"
    assert outputs["should_label"] == "true"
    assert "Issue JSON triage" in summary.read_text(encoding="utf-8")
    assert "never runs the JSON command" in summary.read_text(encoding="utf-8")


def test_valid_codec_proposal_issue_passes(tmp_path):
    body = "## Data-only proposal JSON\n\n" + _fence(CODEC_EXAMPLE)
    completed, receipt, outputs, _ = _run(
        tmp_path, body, title="Codec proposal: E8 example"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "codec"
    assert receipt["result"] == "valid"
    assert receipt["checks"]["codec_registered"] is True
    assert receipt["labels"] == ["submission-valid"]
    assert outputs["should_label"] == "true"


def test_missing_json_is_needs_json(tmp_path):
    body = (ROOT / ".github/ISSUE_TEMPLATE/lane_result.md").read_text(encoding="utf-8")
    completed, receipt, outputs, _ = _run(
        tmp_path, body, title="Lane result: e8.v1.d64.b8.q6.r5"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "lane"
    assert receipt["result"] == "needs-json"
    assert receipt["labels"] == ["submission-needs-json"]
    assert outputs["label"] == "submission-needs-json"


def test_codec_template_placeholder_is_needs_json(tmp_path):
    body = (ROOT / ".github/ISSUE_TEMPLATE/codec_proposal.md").read_text(
        encoding="utf-8"
    )
    completed, receipt, _, _ = _run(
        tmp_path, body, title="Codec proposal: my new codec"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "codec"
    assert receipt["result"] == "needs-json"
    assert receipt["labels"] == ["submission-needs-json"]


def test_malformed_json_is_invalid_and_strict_fail_sets_exit_2(tmp_path):
    body = "## Result JSON\n\n```json\n{ not json\n```\n"
    completed, receipt, _, _ = _run(
        tmp_path, body, title="Lane result: broken", extra_args=("--strict-fail",)
    )
    assert completed.returncode == 2
    assert receipt["result"] == "invalid"
    assert receipt["ok"] is False
    assert any("JSON block" in error for error in receipt["errors"])
    assert receipt["labels"] == ["submission-invalid"]


def test_non_finite_and_duplicate_json_are_rejected(tmp_path):
    raw = json.dumps(LANE_EXAMPLE)
    body = "## Result JSON\n\n```json\n" + raw.replace(
        "16.0", "NaN", 1
    ) + "\n```\n"
    completed, receipt, _, _ = _run(tmp_path, body, title="Lane result: nan")
    assert completed.returncode == 0
    assert receipt["result"] == "invalid"
    assert any("non-finite" in error for error in receipt["errors"])

    duplicate = '{"schema": "mycelium-lane-submission@1", "schema": "x"}'
    body = "## Result JSON\n\n```json\n" + duplicate + "\n```\n"
    _, receipt, _, _ = _run(tmp_path, body, title="Lane result: duplicate")
    assert receipt["result"] == "invalid"
    assert any("duplicate" in error for error in receipt["errors"])


def test_codec_forbidden_field_is_rejected(tmp_path):
    bad = dict(CODEC_EXAMPLE)
    bad["code"] = "os.system('touch /tmp/never')"
    body = "## Data-only proposal JSON\n\n" + _fence(bad)
    _, receipt, _, _ = _run(tmp_path, body, title="Codec proposal: bad")
    assert receipt["kind"] == "codec"
    assert receipt["result"] == "invalid"
    assert receipt["labels"] == ["submission-invalid"]
    assert any("code" in error.lower() for error in receipt["errors"])


def test_lane_extra_fields_and_forbidden_keys_are_rejected(tmp_path):
    for field, value in (
        ("code", "print('not data')"),
        ("url", "https://example.test/result"),
    ):
        bad = json.loads(json.dumps(LANE_EXAMPLE))
        bad[field] = value
        body = "## Result JSON\n\n" + _fence(bad)
        _, receipt, _, _ = _run(tmp_path, body, title="Lane result: unsafe")
        assert receipt["kind"] == "lane"
        assert receipt["result"] == "invalid", field
        assert receipt["labels"] == ["submission-invalid"]
        assert any(
            "unknown fields" in error or "forbidden" in error
            for error in receipt["errors"]
        ), field

    nested = json.loads(json.dumps(LANE_EXAMPLE))
    nested["metrics"]["url"] = "https://example.test/result"
    body = "## Result JSON\n\n" + _fence(nested)
    _, receipt, _, _ = _run(tmp_path, body, title="Lane result: nested unsafe")
    assert receipt["result"] == "invalid"
    assert any("forbidden data-only field" in error for error in receipt["errors"])


def test_valid_digits_lane_result_issue_passes(tmp_path):
    digits = json.loads(json.dumps(LANE_EXAMPLE))
    digits["corpus_profile"] = "digits-64"
    digits["corpus_hash"] = (
        "d86da8d18c2adca62990317dec6d75b22d4c22165129b6833c21a74b8818889a"
    )
    digits["metrics"].update({"recall_at_10": 1.0, "query_count": 64})
    body = "## Result JSON\n\n" + _fence(digits)
    completed, receipt, outputs, _ = _run(
        tmp_path, body, title="Lane result: d4.v1.d64.b4.q2"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "lane"
    assert receipt["result"] == "valid"
    assert receipt["labels"] == ["submission-valid"]
    assert receipt["checks"]["corpus_profile"] == "digits-64"
    assert outputs["label"] == "submission-valid"


def test_tampered_lane_hash_is_invalid(tmp_path):
    bad = json.loads(json.dumps(LANE_EXAMPLE))
    bad["spec_hash"] = "0" * 64
    body = "## Result JSON\n\n" + _fence(bad)
    _, receipt, _, _ = _run(tmp_path, body, title="Lane result: tampered")
    assert receipt["kind"] == "lane"
    assert receipt["result"] == "invalid"
    assert any("spec_hash" in error for error in receipt["errors"])


def test_unknown_schema_is_invalid(tmp_path):
    body = "## Result JSON\n\n" + _fence({"schema": "mycelium-unknown@1"})
    _, receipt, _, _ = _run(tmp_path, body, title="Lane result: unknown")
    assert receipt["result"] == "invalid"
    assert any("schema" in error for error in receipt["errors"])


def test_oversized_issue_body_is_rejected(tmp_path):
    body = b"## Result JSON\n\n" + b"x" * (256 * 1024 + 10)
    completed, receipt, _, _ = _run(
        tmp_path, "", title="Lane result: huge", body_bytes=body
    )
    assert completed.returncode == 0
    assert receipt["result"] == "invalid"
    assert any("exceeds" in error for error in receipt["errors"])


def test_html_comment_placeholders_are_ignored(tmp_path):
    body = (
        "## Result JSON\n\n"
        "<!-- ```json\n{ ... }\n``` -->\n\n"
        + _fence(LANE_EXAMPLE)
    )
    _, receipt, _, _ = _run(tmp_path, body, title="Lane result: commented")
    assert receipt["result"] == "valid"

    only_comment = (
        "## Result JSON\n\n<!-- ```json\n{ ... }\n``` -->\n"
    )
    _, receipt, _, _ = _run(tmp_path, only_comment, title="Lane result: empty")
    assert receipt["result"] == "needs-json"


def test_non_submission_issue_is_not_triage_target(tmp_path):
    body = "A bug report with no submission JSON.\n"
    completed, receipt, outputs, _ = _run(tmp_path, body, title="Bug report: crash")
    assert completed.returncode == 0
    assert receipt["result"] == "not-submission"
    assert receipt["kind"] == "unknown"
    assert receipt["labels"] == []
    assert outputs["should_label"] == "false"


def test_issue_command_is_never_executed(tmp_path):
    sentinel = tmp_path / "command-ran.txt"
    payload = json.loads(json.dumps(LANE_EXAMPLE))
    payload["command"] = (
        "python -m experiments.lane_sweep --force && "
        f"printf executed > {sentinel}"
    )
    body = "## Result JSON\n\n" + _fence(payload)
    completed, receipt, _, _ = _run(tmp_path, body, title="Lane result: sentinel")
    assert completed.returncode == 0
    assert receipt["result"] in {"valid", "invalid"}
    assert not sentinel.exists()


def test_markdown_summary_escapes_untrusted_error_text(tmp_path):
    bad = json.loads(json.dumps(CODEC_EXAMPLE))
    bad["params"] = {"bad <script> | key": 1}
    body = "## Data-only proposal JSON\n\n" + _fence(bad)
    _, receipt, _, summary = _run(tmp_path, body, title="Codec proposal: escape")
    text = summary.read_text(encoding="utf-8")
    assert "<script>" not in text
    assert "&lt;" in text
    assert receipt["result"] == "invalid"


def test_explicit_kind_override_and_strict_finite_output(tmp_path):
    body = _fence(CODEC_EXAMPLE)
    _, receipt, _, _ = _run(
        tmp_path, body, title="Generic title", extra_args=("--kind", "codec")
    )
    assert receipt["kind"] == "codec"
    assert receipt["result"] == "valid"
    encoded = json.dumps(receipt, allow_nan=False)
    assert "NaN" not in encoded
    assert "Infinity" not in encoded


def test_templates_keep_required_contribution_needles():
    lane = (ROOT / ".github/ISSUE_TEMPLATE/lane_result.md").read_text(encoding="utf-8")
    codec = (ROOT / ".github/ISSUE_TEMPLATE/codec_proposal.md").read_text(
        encoding="utf-8"
    )
    for needle in (
        "docs/CODEC_PROPOSALS.md",
        "codec proposal template",
        "mycelium-lane-submission@1",
        "labs/data/lane_submission.schema.json",
        "experiments.lane_worker",
        "experiments.lane_submit",
        "data only",
    ):
        assert needle in lane, needle
    assert "docs/CODEC_PROPOSALS.md" in codec
    assert "lane result template" in codec
    assert (
        "https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md"
        in codec
    )
    assert "data only" in codec.lower()
