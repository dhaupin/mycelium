"""Agent preflight maps changed paths to focused checks without executing paths."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "preflight.py"


def _module():
    spec = importlib.util.spec_from_file_location("preflight", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(args, *, cwd=ROOT):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )


def test_plan_maps_categories_and_always_checks_doctor():
    module = _module()
    result = module.plan(
        [
            "experiments/lane_sweep.py",
            "scripts/lane_rate_floor.py",
            "scripts/verify_lane_issue.py",
            "scripts/validate_issue.py",
            "scripts/pr_contract.py",
            "scripts/run_gate.py",
            "web/src/pages/Lanes.jsx",
            "docs/CODEC_PROPOSALS.md",
            "labs/TASKS.md",
            "CHANGELOG.md",
            "tests/test_sql_insert_floor.py",
            "unknown/path.xyz",
        ],
        root=ROOT,
    )
    names = [check["name"] for check in result["checks"]]
    assert names[0] == "environment-doctor"
    for expected in (
        "lane-sweep",
        "lane-rate-floor",
        "lane-attestation",
        "issue-intake",
        "issue-actions",
        "pr-contract",
        "run-gate",
        "web-build",
        "web-contract",
        "docs-check",
        "task-ids",
        "release-check",
        "sql-focused",
    ):
        assert expected in names, expected
    skipped = {item["path"] for item in result["skipped"]}
    assert "unknown/path.xyz" in skipped
    # Fixed argument lists only; explicit changed paths never become argv text.
    for check in result["checks"]:
        assert all("unknown/path.xyz" not in arg for arg in check["argv"])
    doctor = result["checks"][0]
    assert doctor["argv"][1:] == ["-m", "experiments.doctor"]
    assert "python -m experiments.doctor" == doctor["display"]


def test_unknown_and_outside_paths_are_skipped_without_execution(tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    weird = f"foo;touch {sentinel}"
    completed = _run(
        [
            "--paths",
            weird,
            "unknown.txt",
            str(sentinel),
            "--dry-run",
            "--json",
        ]
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["schema"] == "mycelium-preflight@1"
    assert result["dry_run"] is True
    assert result["ok"] is True
    skip_paths = {item["path"] for item in result["skipped"]}
    # A path that is not absolute and stays inside the repository is reported
    # in its normalized posix form, so compare through Path rather than against
    # the platform's separator. An absolute path outside the root keeps its raw
    # text because normalization refuses it.
    assert Path(weird).as_posix() in skip_paths
    assert "unknown.txt" in skip_paths
    assert str(sentinel) in skip_paths
    parent = _run(["--paths", "../outside.txt", "--dry-run", "--json"])
    assert parent.returncode == 0
    parent_result = json.loads(parent.stdout)
    assert any(item["path"] == "../outside.txt" for item in parent_result["skipped"])
    assert [check["name"] for check in result["checks"]] == ["environment-doctor"]
    assert all("foo;touch" not in arg for check in result["checks"] for arg in check["argv"])
    assert not sentinel.exists()


def test_dry_run_lists_without_running_selected_checks(tmp_path):
    completed = _run(
        [
            "--paths",
            "scripts/verify_lane_issue.py",
            "--dry-run",
            "--json",
        ]
    )
    assert completed.returncode == 0
    result = json.loads(completed.stdout)
    names = [check["name"] for check in result["checks"]]
    assert "environment-doctor" in names
    assert "lane-attestation" in names
    assert all("returncode" not in check for check in result["checks"])
    assert all(check["status"] == "planned" for check in result["checks"])

    human = _run(["--paths", "scripts/verify_lane_issue.py", "--list"])
    assert human.returncode == 0
    assert "Preflight plan" in human.stdout
    assert "lane-attestation" in human.stdout


def test_changed_paths_from_temp_git_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "preflight@example.test")
    _git(repo, "config", "user.name", "Preflight Test")
    (repo / "README.md").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-q", "-m", "base")
    (repo / "README.md").write_text("changed\n", encoding="utf-8")
    (repo / "untracked.txt").write_text("new\n", encoding="utf-8")

    completed = _run(
        [
            "--repo-root",
            str(repo),
            "--changed",
            "--base",
            "HEAD",
            "--dry-run",
            "--json",
        ]
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert "README.md" in result["paths"]
    assert "untracked.txt" in result["paths"]
    names = [check["name"] for check in result["checks"]]
    assert "environment-doctor" in names
    assert "docs-check" in names
    assert {item["path"] for item in result["skipped"]} >= {"untracked.txt"}


def test_run_plan_runs_fixed_commands_and_reports_failure(tmp_path, capsys):
    module = _module()
    good = {
        "checks": [
            {
                "name": "good",
                "display": "python -c pass",
                "argv": [sys.executable, "-c", "print('ok')"],
                "paths": [],
                "status": "planned",
            }
        ],
        "skipped": [],
        "ok": True,
    }
    assert module.run_plan(good, root=tmp_path, json_output=True) == 0
    assert good["checks"][0]["status"] == "passed"
    assert good["checks"][0]["stdout"].strip() == "ok"
    assert capsys.readouterr().out == ""

    bad = {
        "checks": [
            {
                "name": "bad",
                "display": "python -c exit4",
                "argv": [sys.executable, "-c", "raise SystemExit(4)"],
                "paths": [],
                "status": "planned",
            }
        ],
        "skipped": [],
        "ok": True,
    }
    assert module.run_plan(bad, root=tmp_path) == 1
    assert bad["ok"] is False
    assert bad["checks"][0]["returncode"] == 4
    output = capsys.readouterr().out
    assert "::error title=preflight:bad::" in output


def test_cli_runs_selected_checks_by_default():
    completed = _run(["--paths", "unknown.txt", "--json"])
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["dry_run"] is False
    assert result["ok"] is True
    doctor = result["checks"][0]
    assert doctor["name"] == "environment-doctor"
    assert doctor["status"] == "passed"
    assert doctor["returncode"] == 0
    assert "stdout" in doctor


def test_cli_requires_changed_or_paths():
    completed = _run([])
    assert completed.returncode == 2
    assert "--changed" in completed.stderr
