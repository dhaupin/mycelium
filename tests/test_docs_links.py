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
    assert "heading anchors: 0 issues" in result.stdout
    assert "release-version drift: 0" in result.stdout
    assert "corpus-count drift: 0" in result.stdout
    assert "site-claim drift: 0" in result.stdout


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


def test_heading_slug_matches_docs_anchors():
    check_docs = _check_docs()
    assert (
        check_docs.heading_slug("3. T36 preflight and deploy")
        == "3-t36-preflight-and-deploy"
    )
    assert (
        check_docs.heading_slug("3.5 `packed-residual-e8` manifest fields")
        == "35-packed-residual-e8-manifest-fields"
    )
    assert check_docs.heading_slug('What "byte-identical" means') == (
        "what-byte-identical-means"
    )


def test_heading_issues_flags_unknown_anchors_and_duplicate_headings(
    tmp_path: Path, monkeypatch
):
    check_docs = _check_docs()
    docs = tmp_path / "docs"
    docs.mkdir()
    target = docs / "target.md"
    target.write_text(
        "---\npermalink: target\n---\n"
        "# Target\n\n"
        "## Same\n\n"
        "## Same\n\n"
        "```python\n# not a heading\n```\n",
        encoding="utf-8",
    )
    source = docs / "source.md"
    source.write_text(
        "---\npermalink: source\n---\n"
        "# Source\n\n"
        "[good](target.md#same)\n"
        "[bad](target.md#missing)\n"
        "[fenced](target.md#not-a-heading)\n"
        "[root](/mycelium/target#same)\n"
        "[here](#source)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(check_docs, "ROOT", tmp_path)
    issues = check_docs.heading_issues([target, source])
    text = "\n".join(f"{path}: {issue}" for path, issue in issues)
    assert "duplicate heading anchor #same (lines 6 and 8)" in text
    assert "missing heading #missing in docs/target.md" in text
    assert "missing heading #not-a-heading in docs/target.md" in text
    assert text.count("missing heading") == 2
    assert "#same in docs/target.md" not in text.replace(
        "duplicate heading anchor #same", ""
    )


def test_a_trailing_slash_needs_a_directory_permalink():
    check_docs = _check_docs()
    page = ROOT / "docs" / "PUBLISHING.md"
    assert check_docs.permalink_link_resolves("/mycelium/publishing", (page, False))
    assert not check_docs.permalink_link_resolves("/mycelium/publishing/", (page, False))
    assert check_docs.permalink_link_resolves(
        "/mycelium/publish-connectors/", (page, True)
    )


def test_corpus_count_drift_flags_a_wrong_doc_count():
    check_docs = _check_docs()
    counts = check_docs.corpus_counts()
    good = (
        f"PostgreSQL {counts['postgres']}/{counts['postgres']}, "
        f"MySQL {counts['mysql']}/{counts['mysql']}, "
        f"SQLite {counts['sqlite']}/{counts['sqlite']}.\n"
    )
    assert check_docs.corpus_claim_issues(good, counts) == []
    bad = good.replace(f"{counts['postgres']}/{counts['postgres']}", f"{counts['postgres'] - 1}/{counts['postgres']}", 1)
    assert check_docs.corpus_claim_issues(bad, counts)
    wrong_cases = (
        f"`sql/corpus/sqlite/corpus.json` has {counts['sqlite'] - 1} cases.\n"
    )
    assert check_docs.corpus_claim_issues(wrong_cases, counts)


def test_site_claims_match_the_code_metadata():
    check_docs = _check_docs()
    version, routes = check_docs.site_metadata()
    good = f"coreforge {version} builds {routes} routes.\n"
    assert check_docs.site_claim_issues(good, version, routes) == []
    assert check_docs.site_claim_issues(
        good.replace(str(routes), str(routes + 1), 1), version, routes
    )
    assert check_docs.site_claim_issues(
        good.replace(version, "9.9.9", 1), version, routes
    )
