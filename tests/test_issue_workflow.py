"""Tests for the issue-intake workflow security gate and event fixtures."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))
import check_issue_actions as actions  # noqa: E402

WORKFLOWS = ROOT / ".github" / "workflows"
VALIDATE = WORKFLOWS / "validate-issue.yml"
SELFTEST = WORKFLOWS / "validate-issue-selftest.yml"
FIXTURES = ROOT / "tests" / "fixtures" / "issue_events"
PIN = re.compile(r"@[0-9a-f]{40}\b")


def test_repo_issue_workflows_pass_action_gate():
    completed = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_issue_actions.py"), "--json"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    report = json.loads(completed.stdout)
    assert report["schema"] == "mycelium-issue-actions@1"
    assert report["ok"] is True
    names = {entry["name"] for entry in report["workflows"]}
    assert {"validate-issue.yml", "validate-issue-selftest.yml"} <= names
    for entry in report["workflows"]:
        assert entry["ok"] is True
        assert entry["errors"] == []
        assert entry["uses"]


def test_validate_issue_workflow_is_least_privilege_and_pinned():
    text = VALIDATE.read_text(encoding="utf-8")
    assert "pull_request_target" not in text
    assert "secrets." not in text
    assert re.search(r"^permissions:\s*\{\}\s*$", text, re.MULTILINE)
    assert "contents: read" in text
    assert "issues: write" in text
    assert "write-all" not in text
    assert "persist-credentials: false" in text
    assert '--event-file "$GITHUB_EVENT_PATH"' in text
    assert "github.event.issue.body" not in text
    assert "github.event.issue.title" not in text
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
    assert len(uses) == 2
    for value in uses:
        assert PIN.search(value), value
    assert "case \"$LABEL\"" in text
    assert "case \"$ISSUE_NUMBER\"" in text
    for label in (
        "submission-valid",
        "submission-invalid",
        "submission-needs-json",
        "negative-result",
    ):
        assert label in text


def test_selftest_workflow_is_read_only_and_offline():
    text = SELFTEST.read_text(encoding="utf-8")
    assert "pull_request_target" not in text
    assert "issues: write" not in text
    assert "write-all" not in text
    assert re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", text, re.MULTILINE)
    assert "persist-credentials: false" in text
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
    assert len(uses) == 2
    for value in uses:
        assert PIN.search(value), value
    assert "scripts/check_issue_actions.py" in text
    assert "valid_lane_opened.json" in text
    assert "tests/test_issue_validation.py" in text
    assert "tests/test_issue_workflow.py" in text
    for fixture in (
        "valid_lane_opened.json",
        "valid_codec_edited.json",
        "valid_negative_result_opened.json",
        "invalid_negative_result_url.json",
        "invalid_lane_command.json",
        "invalid_codec_forbidden_code.json",
    ):
        assert (FIXTURES / fixture).is_file(), fixture


def test_action_gate_rejects_unpinned_actions():
    text = VALIDATE.read_text(encoding="utf-8").replace(
        "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
        "actions/checkout@v4",
        1,
    )
    report = actions.check_workflow_text(VALIDATE.name, text)
    assert report["ok"] is False
    assert any("pinned" in error for error in report["errors"])


def test_action_gate_rejects_permission_problems():
    original = VALIDATE.read_text(encoding="utf-8")
    bad_top = original.replace("permissions: {}", "permissions: write-all", 1)
    report = actions.check_workflow_text(VALIDATE.name, bad_top)
    assert report["ok"] is False
    assert any("permissions" in error for error in report["errors"])

    missing_top = original.replace("permissions: {}\n", "", 1)
    report = actions.check_workflow_text(VALIDATE.name, missing_top)
    assert report["ok"] is False
    assert any("explicit top-level permissions" in error for error in report["errors"])

    bad_job = original.replace("issues: write", "issues: read", 1)
    report = actions.check_workflow_text(VALIDATE.name, bad_job)
    assert report["ok"] is False
    assert any("triage job permissions" in error for error in report["errors"])

    bad_selftest = SELFTEST.read_text(encoding="utf-8").replace(
        "permissions:\n  contents: read", "permissions:\n  contents: write", 1
    )
    report = actions.check_workflow_text(SELFTEST.name, bad_selftest)
    assert report["ok"] is False
    assert any("write permission" in error for error in report["errors"])


def test_action_gate_rejects_trigger_and_interpolation_problems():
    original = VALIDATE.read_text(encoding="utf-8")
    bad_trigger = original.replace(
        "on:\n  issues:", "on:\n  pull_request_target:\n  issues:", 1
    )
    report = actions.check_workflow_text(VALIDATE.name, bad_trigger)
    assert report["ok"] is False
    assert any("pull_request_target" in error for error in report["errors"])

    extra_trigger = original.replace(
        "    types: [opened, edited, reopened]\n",
        "    types: [opened, edited, reopened]\n  push:\n    branches: [main]\n",
        1,
    )
    report = actions.check_workflow_text(VALIDATE.name, extra_trigger)
    assert report["ok"] is False
    assert any("only by issues events" in error for error in report["errors"])

    injected = original.replace(
        "cat /tmp/mycelium-issue-triage.json\n",
        "cat /tmp/mycelium-issue-triage.json\n          echo ${{ github.event.issue.body }}\n",
        1,
    )
    report = actions.check_workflow_text(VALIDATE.name, injected)
    assert report["ok"] is False
    assert any("untrusted expression" in error for error in report["errors"])

    curl = original.replace(
        "cat /tmp/mycelium-issue-triage.json\n",
        "cat /tmp/mycelium-issue-triage.json\n          curl https://example.test\n",
        1,
    )
    report = actions.check_workflow_text(VALIDATE.name, curl)
    assert report["ok"] is False
    assert any("disallowed" in error for error in report["errors"])


def test_action_gate_rejects_checkout_and_label_problems():
    original = VALIDATE.read_text(encoding="utf-8")
    bad_checkout = original.replace(
        "persist-credentials: false", "persist-credentials: true", 1
    )
    report = actions.check_workflow_text(VALIDATE.name, bad_checkout)
    assert report["ok"] is False
    assert any("persist-credentials" in error for error in report["errors"])

    bad_label_case = original.replace('case "$LABEL" in', 'case "$OTHER" in', 1)
    report = actions.check_workflow_text(VALIDATE.name, bad_label_case)
    assert report["ok"] is False
    assert any("case statement" in error for error in report["errors"])

    missing_label = original.replace("negative-result", "something-else")
    report = actions.check_workflow_text(VALIDATE.name, missing_label)
    assert report["ok"] is False
    assert any("negative-result" in error for error in report["errors"])

    bad_issue_guard = original.replace('case "$ISSUE_NUMBER" in', 'case "$N" in', 1)
    report = actions.check_workflow_text(VALIDATE.name, bad_issue_guard)
    assert report["ok"] is False
    assert any("ISSUE_NUMBER" in error for error in report["errors"])


def test_action_gate_cli_fails_closed_on_bad_file(tmp_path):
    bad = tmp_path / "validate-issue.yml"
    bad.write_text(
        "name: bad\non:\n  issues:\n    types: [opened]\npermissions: write-all\njobs:\n  triage:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/checkout@v4\n",
        encoding="utf-8",
    )
    completed = subprocess.run(
        [sys.executable, str(SCRIPTS / "check_issue_actions.py"), str(bad), "--json"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 1
    report = json.loads(completed.stdout)
    assert report["ok"] is False
    assert report["workflows"][0]["ok"] is False
    assert any("pinned" in error for error in report["workflows"][0]["errors"])
