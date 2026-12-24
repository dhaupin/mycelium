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


def _module():
    spec = importlib.util.spec_from_file_location("verify_lane_issue", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event(tmp_path, submission: dict, *, number: int = 501) -> Path:
    body = "## Result JSON\n\n```json\n" + json.dumps(submission, indent=2) + "\n```\n"
    event = {
        "action": "labeled",
        "label": {"name": "submission-valid"},
        "issue": {
            "number": number,
            "title": "Lane result: e8.v1.d64.b8.q6.r5",
            "body": body,
            "labels": [],
        },
        "repository": {"full_name": "dhaupin/mycelium"},
        "sender": {"login": "contributor"},
    }
    path = tmp_path / "event.json"
    path.write_text(json.dumps(event), encoding="utf-8")
    return path


def _submission():
    from mycelium.lane_lab import lane_submission
    from mycelium.store.lane_spec import LaneSpec

    submission, receipt = lane_submission(LaneSpec.e8(64, 6, 5), "fixed-64")
    assert receipt["valid"] is True
    return submission


def test_verify_reproduces_and_hashes_the_submission(tmp_path):
    submission = _submission()
    submission["command"] = (
        "mycelium lane bench e8.v1.d64.b8.q6.r5 --profile fixed-64; echo INJECTED"
    )
    event = _event(tmp_path, submission)
    result = _module().verify_event(
        event, tmp_path / "verify", trusted_commit="a" * 40, runner_label="unit"
    )
    assert result["reproduced"] is True
    assert result["lane_id"] == "e8.v1.d64.b8.q6.r5"
    assert result["corpus_profile"] == "fixed-64"
    report = (tmp_path / "verify" / "submission.json").read_bytes()
    assert result["report_sha256"] == hashlib.sha256(report).hexdigest()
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
    assert predicate["submitted_metrics"]["bytes_per_code"] == (
        predicate["measured_metrics"]["bytes_per_code"]
    )
    assert "fit_ms" not in predicate["submitted_metrics"]
    comment = (tmp_path / "verify" / "comment.md").read_text()
    assert "Reproduced:** **yes**" in comment
    assert "did not run the issue's `command` field" in comment
    assert "INJECTED" not in comment


def test_verify_reports_a_tampered_metric_as_not_reproduced(tmp_path):
    submission = _submission()
    submission["metrics"]["mse"] = submission["metrics"]["mse"] * 2.0
    event = _event(tmp_path, submission)
    result = _module().verify_event(event, tmp_path / "verify", trusted_commit="b" * 40)
    assert result["reproduced"] is False
    predicate = json.loads((tmp_path / "verify" / "predicate.json").read_text())
    assert "mse" in predicate["mismatched_metrics"]
    assert predicate["reproduced"] is False
    assert "Reproduced:** **no**" in result["comment"]


def test_verify_rejects_an_issue_without_a_valid_lane_submission(tmp_path):
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "action": "labeled",
                "issue": {"number": 7, "title": "Lane result: x", "body": "no json"},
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


def test_workflow_is_trusted_data_only_and_pinned():
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert "pull_request_target" not in text
    assert "secrets." not in text
    assert data["permissions"] == {}
    job = data["jobs"]["verify"]
    assert job["permissions"] == {
        "contents": "read",
        "issues": "write",
        "id-token": "write",
        "attestations": "write",
    }
    assert job["if"] == "github.event.label.name == 'submission-valid'"
    assert "persist-credentials: false" in text
    assert "actions/attest@1e69f48acb82d1966a394da916b4c1698aa569d6" in text
    assert "verify_lane_issue.py" in text
    assert "github.event.issue.body" not in text
    assert "github.event.issue.title" not in text
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", use) for use in uses)

    script = SCRIPT.read_text(encoding="utf-8")
    assert "subprocess" not in script
    assert "os.system" not in script
    assert "eval(" not in script
    assert "exec(" not in script
