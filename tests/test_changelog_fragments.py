"""Changelog fragments and parallel-doc conventions stay enforced."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
FRAGMENTS = ROOT / "changelog.d"
CONTRIBUTING = ROOT / "CONTRIBUTING.md"
TEMPLATE = ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md"
CORE_FORGE_LIB = ROOT / "node_modules" / "coreforge" / "lib"
FRAGMENT_GATE = CORE_FORGE_LIB / "gates" / "check-changelog.cjs"
FRAGMENT_READER = CORE_FORGE_LIB / "changelog-fragments.cjs"
NODE = shutil.which("node")

requires_coreforge = pytest.mark.skipif(
    NODE is None or not FRAGMENT_GATE.is_file() or not FRAGMENT_READER.is_file(),
    reason="node and installed coreforge are required for the live gate checks",
)


def _unreleased_block() -> str:
    text = CHANGELOG.read_text(encoding="utf-8")
    heading = "## [Unreleased]"
    assert heading in text
    after = text.split(heading, 1)[1]
    for marker in ("\n## [", "\n### "):
        if marker in after:
            after = after.split(marker, 1)[0]
            break
    return after


def _tree(root: Path, changelog: str | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "package.json").write_text(
        json.dumps(
            {
                "name": "fixture",
                "version": "1.0.0",
                "files": ["CHANGELOG.md"],
            }
        ),
        encoding="utf-8",
    )
    (root / "CHANGELOG.md").write_text(
        changelog
        or (
            "# Changelog\n\n"
            "## [Unreleased]\n\n"
            "## [1.0.0] - 2026-01-01\n\n"
            "### Added\n\n"
            "- Fixture release.\n"
        ),
        encoding="utf-8",
    )
    (root / "changelog.d").mkdir(exist_ok=True)
    return root


def _gate(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [NODE, str(FRAGMENT_GATE), "--root", str(root)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def _fold(root: Path, *, remove: bool) -> dict:
    script = (
        "const reader = require(process.argv[1]);"
        "const result = reader.fold(process.argv[2], {remove: process.argv[3] === '1'});"
        "process.stdout.write(JSON.stringify(result));"
    )
    completed = subprocess.run(
        [NODE, "-e", script, str(FRAGMENT_READER), str(root), "1" if remove else "0"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(completed.stdout)


def test_changelog_dir_exists_and_unreleased_stays_empty():
    assert FRAGMENTS.is_dir()
    assert (FRAGMENTS / ".gitkeep").is_file()
    assert "###" not in _unreleased_block()
    text = CHANGELOG.read_text(encoding="utf-8")
    assert "changelog.d/" in text.split("## [Unreleased]", 1)[0]
    assert "coreforge release cut" in text


def test_contributing_and_pr_template_record_the_contract():
    contributing = CONTRIBUTING.read_text(encoding="utf-8")
    for needle in (
        "changelog.d/<slug>.md",
        "coreforge release cut",
        "[Unreleased]",
        "labs/TASKS.md",
        "labs/CODEC_SEARCH.md",
        "bookkeeping",
        "labs/reports/",
        "Task ID: none (external proposal)",
        "python scripts/preflight.py --changed",
    ):
        assert needle in contributing, needle

    template = TEMPLATE.read_text(encoding="utf-8")
    for needle in (
        "T###-LANE-<nonce>",
        "Task ID: none (external proposal)",
        "origin/staging",
        "python scripts/preflight.py --changed",
        "changelog.d/<slug>.md",
        "no user-facing change",
        "data-only",
        "trusted default-branch code",
        "git diff --exit-code -- labs/data",
        "git commit -s",
    ):
        assert needle in template, needle


@requires_coreforge
def test_installed_coreforge_gate_accepts_the_repo_fragment_directory():
    completed = _gate(ROOT)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "CHANGELOG: PASS" in completed.stdout
    assert "fragment" in completed.stdout
    assert "open" in completed.stdout


@requires_coreforge
def test_gate_accepts_valid_fragment_and_rejects_invalid_shape(tmp_path):
    root = _tree(tmp_path / "tree")
    fragment = root / "changelog.d" / "demo-change.md"
    fragment.write_text("### Added\n\n- A safe demo entry.\n", encoding="utf-8")
    valid = _gate(root)
    assert valid.returncode == 0, valid.stdout + valid.stderr
    assert "1 fragment open" in valid.stdout

    fragment.write_text("- A bullet before its heading.\n", encoding="utf-8")
    invalid = _gate(root)
    assert invalid.returncode == 1
    assert "before its first" in invalid.stdout

    fragment.write_text("### Improper\n\n- A wrong type.\n", encoding="utf-8")
    wrong_type = _gate(root)
    assert wrong_type.returncode == 1
    assert "not a Keep a Changelog type" in wrong_type.stdout


@requires_coreforge
def test_gate_rejects_unreleased_heading_when_fragments_are_enabled(tmp_path):
    root = _tree(
        tmp_path / "tree",
        changelog=(
            "# Changelog\n\n"
            "## [Unreleased]\n\n"
            "### Added\n\n"
            "- This belongs in a fragment.\n\n"
            "## [1.0.0] - 2026-01-01\n\n"
            "### Added\n\n"
            "- Fixture release.\n"
        ),
    )
    completed = _gate(root)
    assert completed.returncode == 1
    assert "an entry is a file in changelog.d/" in completed.stdout


@requires_coreforge
def test_fold_renders_and_consumes_fragments(tmp_path):
    root = _tree(tmp_path / "tree")
    (root / "changelog.d" / "b.md").write_text(
        "### Fixed\n\n- Second item.\n\n### Added\n\n- B item.\n", encoding="utf-8"
    )
    (root / "changelog.d" / "a.md").write_text(
        "### Added\n\n- A item.\n", encoding="utf-8"
    )

    preview = _fold(root, remove=False)
    assert preview["count"] == 2
    assert "### Added" in preview["body"]
    assert "### Fixed" in preview["body"]
    assert preview["body"].index("A item.") < preview["body"].index("B item.")
    assert (root / "changelog.d" / "a.md").is_file()

    consumed = _fold(root, remove=True)
    assert consumed["count"] == 2
    assert not (root / "changelog.d" / "a.md").exists()
    assert not (root / "changelog.d" / "b.md").exists()
    assert (root / "changelog.d").is_dir()
