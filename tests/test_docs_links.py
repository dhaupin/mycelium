"""The docs we deploy from must not contain dead local links."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_local_markdown_links_resolve():
    result = subprocess.run(
        [sys.executable, "scripts/check_docs.py"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "0 missing" in result.stdout
    assert "release-version drift: 0" in result.stdout


def _check_docs():
    spec = importlib.util.spec_from_file_location(
        "check_docs", ROOT / "scripts" / "check_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_markdown_files_skips_a_deleted_tracked_path(monkeypatch):
    check_docs = _check_docs()
    monkeypatch.setattr(
        check_docs.subprocess,
        "check_output",
        lambda *args, **kwargs: "CHANGELOG.md\ndeleted.md\n",
    )
    names = {path.relative_to(ROOT).as_posix() for path in check_docs.markdown_files()}
    assert "CHANGELOG.md" in names
    assert "deleted.md" not in names


def test_a_trailing_slash_needs_a_directory_permalink():
    check_docs = _check_docs()
    page = ROOT / "docs" / "PUBLISHING.md"
    assert check_docs.permalink_link_resolves("/mycelium/publishing", (page, False))
    assert not check_docs.permalink_link_resolves("/mycelium/publishing/", (page, False))
    assert check_docs.permalink_link_resolves(
        "/mycelium/publish-connectors/", (page, True)
    )
