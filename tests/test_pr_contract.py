"""PR contract: task keys/external marker, base freshness, and workflow security."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "pr_contract.py"
WORKFLOW = ROOT / ".github" / "workflows" / "pr-contract.yml"


def _git(repo: Path, *args: str) -> str:
    completed = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return completed.stdout.strip()


def _repo(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "contract@example.test")
    _git(repo, "config", "user.name", "Contract Test")
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "base")
    base_sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-b", "feature")
    (repo / "b.txt").write_text("feature\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "-m", "feature")
    head_sha = _git(repo, "rev-parse", "HEAD")
    return repo, base_sha, head_sha


def _event(tmp_path: Path, *, title: str, body: str, base: str, head: str) -> Path:
    path = tmp_path / "event.json"
    path.write_text(
        json.dumps(
            {
                "action": "opened",
                "number": 999,
                "pull_request": {
                    "number": 999,
                    "title": title,
                    "body": body,
                    "draft": False,
                    "base": {"ref": "main", "sha": base},
                    "head": {"ref": "feature", "sha": head},
                },
            }
        ),
        encoding="utf-8",
    )
    return path


def _run(args, *, cwd=ROOT):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_task_key_and_external_marker_pass(tmp_path):
    event = _event(
        tmp_path,
        title="T376-OPS-NAP9Q follow-up",
        body="body",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(event), "--json"])
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["schema"] == "mycelium-pr-contract@1"
    assert result["ok"] is True
    assert result["task_keys"] == ["T376-OPS-NAP9Q"]
    assert result["external"] is False

    external = _event(
        tmp_path,
        title="Lane result: e8.v1.d64.b8.q6.r5",
        body="Task ID: none (external proposal)\n\nResult JSON...",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(external), "--json"])
    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout)["external"] is True


def test_missing_or_malformed_task_key_fails(tmp_path):
    missing = _event(
        tmp_path,
        title="Lane result draft",
        body="no key here",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(missing)])
    assert completed.returncode == 1
    assert "canonical task key" in completed.stdout
    assert "Task ID: none (external proposal)" in completed.stdout

    malformed = _event(
        tmp_path,
        title="T376-OPS",
        body="",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(malformed), "--json"])
    assert completed.returncode == 1
    result = json.loads(completed.stdout)
    assert result["ok"] is False
    assert any("malformed" in error for error in result["errors"])


def test_a_title_key_range_is_not_a_malformed_key(tmp_path):
    # Issue #246: "T375-T382" names a span of keys, so the gate must ask for a
    # declaration instead of calling the span malformed.
    ranged = _event(
        tmp_path,
        title="feat(lanes): post-PR #243 follow-ups (T375-T382)",
        body="Follow-ups from the previous round.",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(ranged), "--json"])
    assert completed.returncode == 1
    result = json.loads(completed.stdout)
    assert result["ok"] is False
    assert not any("malformed" in error for error in result["errors"])
    assert any("canonical task key" in error for error in result["errors"])

    legacy = _event(
        tmp_path,
        title="Legacy keys T1-T254 stay valid",
        body="",
        base="c" * 40,
        head="d" * 40,
    )
    completed = _run(["--event-file", str(legacy), "--json"])
    assert completed.returncode == 1
    result = json.loads(completed.stdout)
    assert not any("malformed" in error for error in result["errors"])

    declared = _event(
        tmp_path,
        title="feat(lanes): post-PR #243 follow-ups (T375-T382)",
        body="Task ID: T377-WEB-5X3FD\n",
        base="e" * 40,
        head="f" * 40,
    )
    completed = _run(["--event-file", str(declared), "--json"])
    assert completed.returncode == 0, completed.stdout
    result = json.loads(completed.stdout)
    assert result["task_keys"] == ["T377-WEB-5X3FD"]


def test_body_key_is_accepted_and_invalid_json_fails_closed(tmp_path):
    event = _event(
        tmp_path,
        title="Lane work",
        body="Task ID: T377-WEB-5X3FD\n",
        base="a" * 40,
        head="b" * 40,
    )
    completed = _run(["--event-file", str(event), "--json"])
    assert completed.returncode == 0
    assert json.loads(completed.stdout)["task_keys"] == ["T377-WEB-5X3FD"]

    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    failed = _run(["--event-file", str(bad)])
    assert failed.returncode == 2
    assert "not valid JSON" in failed.stderr

    wrong = tmp_path / "wrong.json"
    wrong.write_text("{}", encoding="utf-8")
    failed = _run(["--event-file", str(wrong)])
    assert failed.returncode == 2


def test_fresh_base_pass_and_stale_base_failure_in_temp_repo(tmp_path):
    repo, base_sha, head_sha = _repo(tmp_path)
    event = _event(
        tmp_path,
        title="T376-OPS-NAP9Q feature",
        body="",
        base=base_sha,
        head=head_sha,
    )
    args = [
        "--event-file",
        str(event),
        "--repo-root",
        str(repo),
        "--check-fresh-base",
        "--base-ref",
        "main",
        "--head-ref",
        "feature",
        "--json",
    ]
    completed = _run(args)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    result = json.loads(completed.stdout)
    assert result["fresh_base"]["fresh"] is True
    assert result["fresh_base"]["errors"] == []

    _git(repo, "checkout", "-q", "main")
    (repo / "c.txt").write_text("new base\n", encoding="utf-8")
    _git(repo, "add", "c.txt")
    _git(repo, "commit", "-q", "-m", "advance main")
    new_base = _git(repo, "rev-parse", "HEAD")
    stale_event = _event(
        tmp_path,
        title="T376-OPS-NAP9Q feature",
        body="",
        base=new_base,
        head=head_sha,
    )
    stale = _run(
        [
            "--event-file",
            str(stale_event),
            "--repo-root",
            str(repo),
            "--check-fresh-base",
            "--base-ref",
            "main",
            "--head-ref",
            "feature",
            "--json",
        ]
    )
    assert stale.returncode == 1
    stale_result = json.loads(stale.stdout)
    assert stale_result["fresh_base"]["fresh"] is False
    assert any("stale" in error and "rebase" in error for error in stale_result["errors"])


def test_workflow_is_least_privilege_pinned_and_does_not_interpolate_pr_data():
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    triggers = data.get("on") or data.get(True)
    assert set(triggers) == {"pull_request"}
    types = set(triggers["pull_request"]["types"])
    assert {
        "opened",
        "edited",
        "synchronize",
        "reopened",
        "ready_for_review",
    } <= types
    assert data["permissions"] == {"contents": "read"}
    assert "pull_request_target" not in text
    assert "secrets." not in text
    assert "read-all" not in text
    assert "write-all" not in text
    assert "persist-credentials: false" in text
    assert "fetch-depth: 0" in text
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
    assert len(uses) == 2
    assert all(re.search(r"@[0-9a-f]{40}$", use) for use in uses)
    assert any(use.startswith("actions/checkout@") for use in uses)
    assert any(use.startswith("actions/setup-python@") for use in uses)
    job = data["jobs"]["contract"]
    assert "permissions" not in job
    run_blocks = [
        step.get("run", "")
        for step in job["steps"]
        if isinstance(step, dict) and isinstance(step.get("run"), str)
    ]
    run_text = "\n".join(run_blocks)
    assert "scripts/pr_contract.py" in run_text
    assert "$GITHUB_EVENT_PATH" in run_text
    assert "--check-fresh-base" in run_text
    assert "--base-ref" in run_text
    assert "--head-ref" in run_text
    assert "${{" not in run_text
    env = job["steps"][-1]["env"]
    assert "github.base_ref" in env["BASE_REF"]
    assert "github.event.pull_request.number" in env["PR_NUMBER"]
    script = SCRIPT.read_text(encoding="utf-8")
    assert "shell=True" not in script
    assert "eval(" not in script
    assert "exec(" not in script
