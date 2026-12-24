"""Lane-result reproduction and attestation inputs stay trusted and data-only."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github/workflows/verify-lane-result.yml"
SCRIPT = ROOT / "scripts/verify_lane_issue.py"
FIXTURE = ROOT / "tests/fixtures/issue_events/valid_lane_opened.json"


def _module():
    spec = importlib.util.spec_from_file_location("verify_lane_issue", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _body(submission: dict, suffix: str = "") -> str:
    return (
        "## Result JSON\n\n```json\n"
        + json.dumps(submission, indent=2)
        + "\n```\n"
        + suffix
    )


def _event(
    tmp_path,
    submission: dict,
    *,
    number: int = 501,
    updated_at: str = "2026-12-24T01:02:03Z",
    action: str = "labeled",
    labels: list[str] | None = None,
    suffix: str = "",
    name: str = "event.json",
) -> Path:
    body = _body(submission, suffix)
    event = {
        "action": action,
        "label": {"name": "submission-valid"},
        "issue": {
            "number": number,
            "title": "Lane result: e8.v1.d64.b8.q6.r5",
            "body": body,
            "updated_at": updated_at,
            "labels": labels if labels is not None else ["submission-valid"],
        },
        "repository": {"full_name": "dhaupin/mycelium"},
        "sender": {"login": "contributor"},
    }
    path = tmp_path / name
    path.write_text(json.dumps(event), encoding="utf-8")
    return path


def _submission():
    from mycelium.lane_lab import lane_submission
    from mycelium.store.lane_spec import LaneSpec

    submission, receipt = lane_submission(LaneSpec.e8(64, 6, 5), "fixed-64")
    assert receipt["valid"] is True
    return submission


def _event_body_sha(path: Path) -> str:
    event = json.loads(path.read_text(encoding="utf-8"))
    return hashlib.sha256(event["issue"]["body"].encode("utf-8")).hexdigest()


def test_verify_reproduces_and_hashes_the_submission(tmp_path):
    submission = _submission()
    submission["command"] = (
        "mycelium lane bench e8.v1.d64.b8.q6.r5 --profile fixed-64; echo INJECTED"
    )
    event = _event(tmp_path, submission, updated_at="2026-12-24T04:05:06Z")
    result = _module().verify_event(
        event, tmp_path / "verify", trusted_commit="a" * 40, runner_label="unit"
    )
    assert result["reproduced"] is True
    assert result["lane_id"] == "e8.v1.d64.b8.q6.r5"
    assert result["corpus_profile"] == "fixed-64"
    report = (tmp_path / "verify" / "submission.json").read_bytes()
    assert result["report_sha256"] == hashlib.sha256(report).hexdigest()
    expected_body_sha = _event_body_sha(event)
    assert result["body_sha256"] == expected_body_sha
    assert result["updated_at"] == "2026-12-24T04:05:06Z"
    assert result["comment_marker"] == (
        "<!-- mycelium-lane-attestation:"
        f"body={expected_body_sha}:report={result['report_sha256']} -->"
    )
    predicate = json.loads((tmp_path / "verify" / "predicate.json").read_text())
    assert predicate["schema"] == "mycelium-lane-attestation@1"
    assert predicate["predicateType"] == (
        "https://mycelium.creadev.org/attestations/lane-reproduction/v1"
    )
    assert predicate["reproduced"] is True
    assert predicate["mismatched_metrics"] == []
    assert predicate["trusted_commit"] == "a" * 40
    assert predicate["runner"]["name"] == "unit"
    assert predicate["subject"]["sha256"] == result["report_sha256"]
    assert predicate["issue"]["number"] == 501
    assert predicate["issue"]["body_sha256"] == expected_body_sha
    assert predicate["issue"]["updated_at"] == "2026-12-24T04:05:06Z"
    assert predicate["submitted_metrics"]["bytes_per_code"] == (
        predicate["measured_metrics"]["bytes_per_code"]
    )
    assert "fit_ms" not in predicate["submitted_metrics"]
    comment = (tmp_path / "verify" / "comment.md").read_text()
    assert "Reproduced:** **yes**" in comment
    assert f"**Issue body sha256:** `{expected_body_sha}`" in comment
    assert "**Issue updated at:** `2026-12-24T04:05:06Z`" in comment
    assert result["comment_marker"] in comment
    assert "did not run the issue's `command` field" in comment
    assert "INJECTED" not in comment


def test_edit_changes_body_hash_marker_and_updated_at(tmp_path):
    module = _module()
    submission = _submission()
    first = _event(
        tmp_path,
        submission,
        updated_at="2026-12-24T01:00:00Z",
        name="first.json",
    )
    edited = _event(
        tmp_path,
        submission,
        updated_at="2026-12-24T01:05:00Z",
        suffix="\nClarified the profile in prose only.\n",
        name="edited.json",
    )
    old = module.verify_event(first, tmp_path / "old", trusted_commit="a" * 40)
    new = module.verify_event(edited, tmp_path / "new", trusted_commit="a" * 40)
    assert old["reproduced"] is True
    assert new["reproduced"] is True
    assert old["report_sha256"] == new["report_sha256"]  # same JSON subject
    assert old["body_sha256"] != new["body_sha256"]
    assert old["updated_at"] != new["updated_at"]
    assert old["comment_marker"] != new["comment_marker"]
    assert old["comment_marker"] not in new["comment"]
    predicate = json.loads((tmp_path / "new" / "predicate.json").read_text())
    assert predicate["issue"]["body_sha256"] == new["body_sha256"]
    assert predicate["issue"]["updated_at"] == "2026-12-24T01:05:00Z"


def test_verify_reports_a_tampered_metric_as_not_reproduced(tmp_path):
    submission = _submission()
    submission["metrics"]["mse"] = submission["metrics"]["mse"] * 2.0
    event = _event(tmp_path, submission)
    result = _module().verify_event(event, tmp_path / "verify", trusted_commit="b" * 40)
    assert result["reproduced"] is False
    predicate = json.loads((tmp_path / "verify" / "predicate.json").read_text())
    assert "mse" in predicate["mismatched_metrics"]
    assert predicate["reproduced"] is False
    assert predicate["issue"]["body_sha256"] == _event_body_sha(event)
    assert "Reproduced:** **no**" in result["comment"]
    assert result["comment_marker"] in result["comment"]


def test_verify_rejects_an_issue_without_a_valid_lane_submission(tmp_path):
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "action": "edited",
                "issue": {
                    "number": 7,
                    "title": "Lane result: x",
                    "body": "no json",
                    "updated_at": "2026-12-24T00:00:00Z",
                    "labels": ["submission-valid"],
                },
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="not a valid lane submission"):
        _module().verify_event(event, tmp_path / "verify")


def test_cli_writes_outputs_and_fails_closed(tmp_path):
    submission = _submission()
    event = _event(tmp_path, submission)
    output = tmp_path / "github-output.txt"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--event-file",
            str(event),
            "--out-dir",
            str(tmp_path / "verify"),
            "--trusted-commit",
            "c" * 40,
            "--runner",
            "cli-test",
            "--github-output",
            str(output),
            "--summary",
            str(tmp_path / "summary.md"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    lines = output.read_text(encoding="utf-8")
    assert "reproduced=true" in lines
    assert f"lane_id=e8.v1.d64.b8.q6.r5" in lines
    assert "report_sha256=" in lines
    assert f"body_sha256={_event_body_sha(event)}" in lines
    assert "comment_marker=<!-- mycelium-lane-attestation:body=" in lines
    assert "Lane result reproduction" in (tmp_path / "summary.md").read_text()
    assert (tmp_path / "verify" / "predicate.json").is_file()

    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    failed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--event-file",
            str(bad),
            "--out-dir",
            str(tmp_path / "bad-verify"),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert failed.returncode == 2


def test_committed_fixture_reproduces_for_the_selftest(tmp_path):
    result = _module().verify_event(
        FIXTURE,
        tmp_path / "selftest",
        trusted_commit="d" * 40,
        runner_label="selftest",
    )
    assert result["reproduced"] is True
    assert result["lane_id"] == "d4.v1.d64.b4.q2"
    assert result["corpus_profile"] == "synthetic-64"
    assert result["body_sha256"] == _event_body_sha(FIXTURE)
    assert result["updated_at"] == "2026-12-24T00:00:00Z"
    predicate = json.loads((tmp_path / "selftest" / "predicate.json").read_text())
    assert predicate["issue"]["body_sha256"] == result["body_sha256"]
    assert predicate["issue"]["updated_at"] == result["updated_at"]
    assert result["comment_marker"] in result["comment"]


def _steps_with_uses(job: dict) -> list[str]:
    return [
        step["uses"]
        for step in job.get("steps", [])
        if isinstance(step, dict) and isinstance(step.get("uses"), str)
    ]


def test_workflow_is_trusted_data_only_and_pinned():
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    triggers = data.get("on", data.get(True))
    assert "pull_request_target" not in text
    assert "secrets." not in text
    assert data["permissions"] == {}
    assert triggers["issues"]["types"] == ["labeled", "edited"]
    assert "workflow_dispatch" in triggers

    assert "github.event.issue.body" not in text
    assert "github.event.issue.title" not in text
    assert "GITHUB_EVENT_PATH" in text

    verify = data["jobs"]["verify"]
    assert verify["permissions"] == {
        "contents": "read",
        "issues": "write",
        "id-token": "write",
        "attestations": "write",
    }
    verify_if = " ".join(verify["if"].split())
    assert "github.event_name == 'issues'" in verify_if
    assert "github.event.action == 'labeled'" in verify_if
    assert "github.event.label.name == 'submission-valid'" in verify_if
    assert "github.event.action == 'edited'" in verify_if
    assert "contains(github.event.issue.labels.*.name, 'submission-valid')" in verify_if
    assert "persist-credentials: false" in text
    assert "actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6" in text
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in text
    assert "verify_lane_issue.py" in text
    assert '--remove-label "submission-valid"' in text
    assert "COMMENT_MARKER" in text
    assert "gh api" in text
    assert "grep -Fq -- \"$COMMENT_MARKER\"" in text
    assert "mycelium-lane-invalid:" in text
    assert "Upload verification outputs" in text

    selftest = data["jobs"]["selftest"]
    assert selftest["if"] == "github.event_name == 'workflow_dispatch'"
    assert selftest["permissions"] == {
        "contents": "read",
        "id-token": "write",
        "attestations": "write",
    }
    selftest_steps = selftest["steps"]
    selftest_text = json.dumps(selftest)
    assert "issues" not in selftest["permissions"]
    assert "gh issue comment" not in selftest_text
    assert "tests/fixtures/issue_events/valid_lane_opened.json" in text
    assert "gh attestation verify /tmp/lane-verify-selftest/submission.json" in text
    assert "actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6" in _steps_with_uses(selftest)
    assert "actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9" in _steps_with_uses(verify)
    assert len(selftest_steps) >= 5

    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", use) for use in uses)

    script = SCRIPT.read_text(encoding="utf-8")
    assert "subprocess" not in script
    assert "os.system" not in script
    assert "eval(" not in script
    assert "exec(" not in script
