from __future__ import annotations

import pytest

from scripts.release_notes import extract_notes, main

CHANGELOG = """# Changelog

## [Unreleased]

- Not released yet.

## [0.3.0] - 2026-12-14

### Added

- A release object with notes.

### Fixed

- A verified artifact.

## [0.2.0] - 2026-12-12

- Older release.
"""


def test_extracts_only_the_requested_dated_section():
    notes = extract_notes(CHANGELOG, "0.3.0")

    assert "A release object with notes." in notes
    assert "A verified artifact." in notes
    assert "Older release." not in notes
    assert notes.endswith("\n")


def test_refuses_an_empty_release_section():
    text = "## [0.3.0] - 2026-12-14\n\n## [0.2.0] - 2026-12-12\n\n- old\n"

    with pytest.raises(ValueError, match="empty"):
        extract_notes(text, "0.3.0")


def test_refuses_unreleased():
    with pytest.raises(ValueError, match="dated version"):
        extract_notes(CHANGELOG, "Unreleased")


def test_refuses_a_missing_section():
    with pytest.raises(ValueError, match="no \\[0.3.1\\]"):
        extract_notes(CHANGELOG, "0.3.1")


def test_refuses_an_undated_section():
    text = "## [0.3.0]\n\n- undated\n"

    with pytest.raises(ValueError, match="has no date"):
        extract_notes(text, "0.3.0")


def test_cli_writes_notes_and_fails_closed(tmp_path):
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(CHANGELOG, encoding="utf-8")

    assert main(["--version", "0.3.0", "--changelog", str(changelog)]) == 0
    assert main(["--version", "Unreleased", "--changelog", str(changelog)]) == 1
    assert main(["--version", "9.9.9", "--changelog", str(changelog)]) == 1
