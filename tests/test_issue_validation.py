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


FIXTURES = ROOT / "tests" / "fixtures" / "issue_events"
NEGATIVE_ARCHIVE = ROOT / "labs" / "data" / "codec_negative_results.json"
NEGATIVE_EXAMPLE = {
    "schema": "mycelium-codec-negative-result@1",
    "id": "fixture-negative-result",
    "title": "Fixture negative result",
    "hypothesis": "A fixture entry is validated as data.",
    "verdict": "deferred",
    "summary": "Fixture only; not an archived claim.",
    "reason": "Used to test the negative result intake.",
    "evidence": ["labs/reports/T270_ROTATION_SWEEP.md"],
    "sources": ["labs/reports/T270_ROTATION_SWEEP.md"],
    "tags": ["fixture"],
    "control": {
        "lane_id": "e8.v1.d64.b8.q6.r5",
        "profile": "fixed-128",
        "matched": True,
        "evidence": "labs/reports/T270_ROTATION_SWEEP.md",
    },
    "date": "2026-12-24",
}


def _run_event(tmp_path, event_path, *, extra_args=()):
    output_path = tmp_path / "github-output.txt"
    summary_path = tmp_path / "summary.md"
    command = [
        sys.executable,
        str(SCRIPT),
        "--event-file",
        str(event_path),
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
    receipt = json.loads(completed.stdout) if completed.stdout.strip() else {}
    outputs = {}
    if output_path.exists():
        for line in output_path.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                outputs[key] = value
    return completed, receipt, outputs, summary_path


def test_valid_negative_result_event_passes_without_touching_archive(tmp_path):
    before = NEGATIVE_ARCHIVE.read_bytes()
    completed, receipt, outputs, summary = _run_event(
        tmp_path, FIXTURES / "valid_negative_result_opened.json"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "negative"
    assert receipt["result"] == "valid"
    assert receipt["labels"] == ["negative-result"]
    assert receipt["checks"]["verdict"] == "deferred"
    assert receipt["checks"]["evidence_count"] == 1
    assert receipt["checks"]["control_lane"] == "e8.v1.d64.b8.q6.r5"
    assert receipt["checks"]["control_matched"] is True
    assert outputs["label"] == "negative-result"
    assert outputs["should_label"] == "true"
    assert outputs["issue_number"] == "103"
    assert "negative-result" in summary.read_text(encoding="utf-8")
    assert NEGATIVE_ARCHIVE.read_bytes() == before


def test_negative_result_template_event_needs_json(tmp_path):
    completed, receipt, outputs, _ = _run_event(
        tmp_path, FIXTURES / "negative_result_template_needs_json.json"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "negative"
    assert receipt["result"] == "needs-json"
    assert receipt["labels"] == ["submission-needs-json"]
    assert outputs["label"] == "submission-needs-json"


def test_invalid_negative_result_fixture_is_rejected(tmp_path):
    completed, receipt, outputs, _ = _run_event(
        tmp_path, FIXTURES / "invalid_negative_result_url.json"
    )
    assert completed.returncode == 0
    assert receipt["kind"] == "negative"
    assert receipt["result"] == "invalid"
    assert receipt["labels"] == ["submission-invalid"]
    assert outputs["label"] == "submission-invalid"
    text = " ".join(receipt["errors"])
    assert "unknown fields" in text
    assert "URL" in text
    assert "parent" in text


def test_negative_result_validation_edges(tmp_path):
    def run(payload, **kwargs):
        body = "## Negative result JSON\n\n" + _fence(payload)
        return _run(tmp_path, body, title="Negative result: edge", **kwargs)[1]

    base = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    assert run(base)["result"] == "valid"

    for field, value, needle in (
        ("verdict", "accepted", "verdict"),
        ("date", "2026-02-31", "date"),
        ("tags", ["Bad Tag"], "tags"),
        ("title", "", "title"),
        ("evidence", [], "evidence"),
        ("sources", ["labs/reports/../PRD_INDEX.md"], "sources"),
        ("id", "Bad_ID", "id"),
    ):
        bad = json.loads(json.dumps(NEGATIVE_EXAMPLE))
        bad[field] = value
        receipt = run(bad)
        assert receipt["result"] == "invalid", field
        assert any(needle in error for error in receipt["errors"]), (field, receipt["errors"])

    duplicate = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    duplicate["evidence"] = ["labs/reports/T270_ROTATION_SWEEP.md"] * 2
    receipt = run(duplicate)
    assert receipt["result"] == "invalid"
    assert any("duplicate" in error for error in receipt["errors"])

    missing = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    missing["evidence"] = ["labs/reports/not-committed-yet.md"]
    receipt = run(missing)
    assert receipt["result"] == "valid"
    assert any("not found" in warning for warning in receipt["warnings"])

    code = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    code["code"] = "exec('never')"
    receipt = run(code)
    assert receipt["result"] == "invalid"
    assert any("unknown fields" in error for error in receipt["errors"])

    huge = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    huge["summary"] = "x" * 3000
    assert run(huge)["result"] == "invalid"

    missing_control = json.loads(json.dumps(NEGATIVE_EXAMPLE))
    del missing_control["control"]
    receipt = run(missing_control)
    assert receipt["result"] == "invalid"
    assert any("control" in error for error in receipt["errors"])

    for bad_control, needle in (
        ({"lane_id": "e8.v1.d64.b8.q6.r5", "profile": "fixed-128", "matched": False}, "matched"),
        ({"lane_id": "../lane", "profile": "fixed-128", "matched": True}, "lane_id"),
        ({"lane_id": "e8.v1.d64.b8.q6.r5", "profile": "Bad Profile", "matched": True}, "profile"),
        ({"lane_id": "e8.v1.d64.b8.q6.r5", "profile": "fixed-128", "matched": True, "command": "x"}, "unknown fields"),
        (
            {
                "lane_id": "e8.v1.d64.b8.q6.r5",
                "profile": "fixed-128",
                "matched": True,
                "evidence": "https://example.test/receipt.json",
            },
            "URL",
        ),
    ):
        bad = json.loads(json.dumps(NEGATIVE_EXAMPLE))
        bad["control"] = bad_control
        receipt = run(bad)
        assert receipt["result"] == "invalid", bad_control
        assert any(needle in error for error in receipt["errors"]), (
            bad_control,
            receipt["errors"],
        )

    raw = json.dumps(NEGATIVE_EXAMPLE).replace('"deferred"', "NaN", 1)
    body = "## Negative result JSON\n\n```json\n" + raw + "\n```"
    receipt = _run(tmp_path, body, title="Negative result: nan")[1]
    assert receipt["result"] == "invalid"
    assert any("non-finite" in error for error in receipt["errors"])

    oversize_block = "## Negative result JSON\n\n```json\n{\"x\": \"" + "x" * (32 * 1024) + "\"}\n```"
    receipt = _run(tmp_path, oversize_block, title="Negative result: big block")[1]
    assert receipt["result"] == "invalid"
    assert any("exceeds" in error for error in receipt["errors"])


def test_event_fixtures_triage_matrix(tmp_path):
    expectations = {
        "valid_lane_opened.json": ("lane", "valid", ["submission-valid"]),
        "valid_codec_edited.json": ("codec", "valid", ["submission-valid"]),
        "valid_negative_result_opened.json": ("negative", "valid", ["negative-result"]),
        "invalid_negative_result_url.json": ("negative", "invalid", ["submission-invalid"]),
        "invalid_lane_command.json": ("lane", "invalid", ["submission-invalid"]),
        "invalid_codec_forbidden_code.json": ("codec", "invalid", ["submission-invalid"]),
        "negative_result_template_needs_json.json": (
            "negative",
            "needs-json",
            ["submission-needs-json"],
        ),
    }
    for name, (kind, result, labels) in expectations.items():
        completed, receipt, outputs, _ = _run_event(tmp_path, FIXTURES / name)
        assert completed.returncode == 0, name
        assert receipt["kind"] == kind, name
        assert receipt["result"] == result, name
        assert receipt["labels"] == labels, name
        assert set(receipt["labels"]) <= set(
            {
                "submission-valid",
                "submission-invalid",
                "submission-needs-json",
                "negative-result",
            }
        )
        assert outputs["label"] == labels[0]
        assert outputs["should_label"] == "true"


def test_event_replay_never_executes_issue_commands(tmp_path):
    sentinel = Path("/tmp/mycelium-issue-command-ran")
    if sentinel.exists():
        sentinel.unlink()
    for name in ("invalid_lane_command.json", "invalid_codec_forbidden_code.json"):
        completed, receipt, _, _ = _run_event(tmp_path, FIXTURES / name, extra_args=("--strict-fail",))
        assert completed.returncode == 2
        assert receipt["result"] == "invalid"
    assert not sentinel.exists()


def test_bad_event_file_fails_closed(tmp_path):
    bad = tmp_path / "event.json"
    bad.write_text("{not json", encoding="utf-8")
    completed, receipt, _, _ = _run_event(tmp_path, bad)
    assert completed.returncode == 2
    assert receipt == {}
    assert "strict JSON" in completed.stderr

    not_issue = tmp_path / "not-issue.json"
    not_issue.write_text(json.dumps({"action": "opened"}), encoding="utf-8")
    completed, receipt, _, _ = _run_event(tmp_path, not_issue)
    assert completed.returncode == 2
    assert receipt == {}
    assert "issue object" in completed.stderr


def test_negative_result_schema_and_template():
    schema = json.loads(
        (ROOT / "schemas/negative_result.schema.json").read_text(encoding="utf-8")
    )
    assert schema["properties"]["schema"]["const"] == "mycelium-codec-negative-result@1"
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) >= {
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
    }
    control_schema = schema["properties"]["control"]
    assert set(control_schema["required"]) == {"lane_id", "profile", "matched"}
    assert control_schema["properties"]["matched"]["const"] is True
    verdicts = set(schema["properties"]["verdict"]["enum"])
    archive = json.loads(NEGATIVE_ARCHIVE.read_text(encoding="utf-8"))
    assert verdicts == {row["verdict"] for row in archive["results"]}
    template = (ROOT / ".github/ISSUE_TEMPLATE/negative_result.md").read_text(
        encoding="utf-8"
    )
    for needle in (
        "mycelium-codec-negative-result@1",
        "schemas/negative_result.schema.json",
        "rejected-measured",
        "data only",
        "control",
        "```json",
        "{ ... }",
    ):
        assert needle in template, needle
