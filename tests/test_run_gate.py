"""The CI gate wrapper preserves exit codes and names the failed gate."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "run_gate.py"
WORKFLOW = ROOT / ".github" / "workflows" / "test.yml"


def _run(args, *, env=None, cwd=ROOT):
    merged = os.environ.copy()
    if env:
        merged.update(env)
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        env=merged,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def test_success_preserves_zero_and_prints_no_error(tmp_path):
    summary = tmp_path / "summary.md"
    completed = _run(
        [
            "demo",
            "--",
            sys.executable,
            "-c",
            "print('gate output')",
        ],
        env={"GITHUB_STEP_SUMMARY": str(summary)},
    )
    assert completed.returncode == 0
    assert "gate output" in completed.stdout
    assert "::error title=gate:demo" not in completed.stdout
    assert not summary.exists()


def test_failure_preserves_exit_code_and_names_gate(tmp_path):
    summary = tmp_path / "nested" / "summary.md"
    completed = _run(
        [
            "coreforge-check",
            "--",
            sys.executable,
            "-c",
            "import sys; print('detail line'); raise SystemExit(5)",
        ],
        env={"GITHUB_STEP_SUMMARY": str(summary)},
    )
    assert completed.returncode == 5
    assert "detail line" in completed.stdout
    assert (
        "::error title=gate:coreforge-check::"
        "gate coreforge-check failed with exit code 5" in completed.stdout
    )
    text = summary.read_text(encoding="utf-8")
    assert "coreforge-check" in text
    assert "exit 5" in text


def test_command_is_not_run_through_a_shell(tmp_path):
    sentinel = tmp_path / "sentinel.txt"
    completed = _run(
        [
            "literal",
            "--",
            sys.executable,
            "-c",
            "import sys; print(repr(sys.argv[1:]))",
            "a;b",
            f"> {sentinel}",
        ],
        cwd=tmp_path,
    )
    assert completed.returncode == 0
    assert "['a;b'" in completed.stdout
    assert not sentinel.exists()


def test_invalid_or_missing_command_fails_closed(tmp_path):
    bad_name = _run(["bad name", "--", sys.executable, "-c", "pass"])
    assert bad_name.returncode == 2
    missing = _run(["demo"])
    assert missing.returncode == 2
    not_found = _run(["demo", "--", str(tmp_path / "no-such-command")])
    assert not_found.returncode == 127
    assert "::error title=gate:demo::" in not_found.stdout


def test_test_workflow_wraps_gate_steps_and_keeps_original_commands():
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    runs = []
    for job in data["jobs"].values():
        for step in job.get("steps", []):
            if isinstance(step, dict) and isinstance(step.get("run"), str):
                runs.append(step["run"])
    wrapped = "\n".join(run for run in runs if "scripts/run_gate.py" in run)
    expected = {
        "check-docs": "python scripts/check_docs.py",
        "task-ids": "python scripts/task_ids.py check",
        "check-release": "python scripts/check_release.py",
        "check-extensions": "python scripts/check_extensions.py",
        "generate-releases": "python scripts/generate_releases.py --check",
        "live-frame": "python scripts/live_frame.py --check",
        "sync-check": "npm run sync:check",
        "lint-packs": "npm run lint:packs",
        "build": "npm run build",
        "eyes-gate": "npm run eyes:gate",
        "eyes-check": "npm run eyes:check",
        "coreforge-check": "npm run check",
        "doctor": "npm run doctor",
        "npm-package": "npm run check:package",
        "web-contract": "tests/test_web_contract.py",
    }
    for name, command in expected.items():
        assert re.search(rf"run_gate\.py {re.escape(name)} -- ", wrapped), name
        assert command in wrapped, (name, command)
    # Existing static workflow tests look for these exact tokens.
    for token in (
        "npm run lint:packs",
        "npm run check",
        "scripts/live_frame.py --check",
    ):
        assert token in text
