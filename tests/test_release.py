import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/check_release.py"


def _run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _version():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]


def test_release_versions_agree():
    result = _run()
    assert result.returncode == 0, result.stderr
    assert _version() in result.stdout


def test_release_tag_matches_packaged_version():
    result = _run("--tag", f"v{_version()}")
    assert result.returncode == 0, result.stderr


def test_release_tag_mismatch_fails():
    result = _run("--tag", "v999.999.999")
    assert result.returncode == 1
    assert "does not match" in result.stderr
