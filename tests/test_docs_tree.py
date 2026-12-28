"""Docs pages, navigation, and frontmatter form one closed, unique tree."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
NAV = DOCS / "_data" / "nav.yml"


def _frontmatter(text: str):
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            body = "\n".join(lines[1:index])
            data = yaml.safe_load(body)
            return data if isinstance(data, dict) else None
    return None


def _normalize_url(value: str) -> str:
    value = value.strip()
    if value == "/":
        return "/"
    return "/" + value.strip("/") + ("/" if value.endswith("/") else "")


def docs_tree_issues(docs_dir: Path, nav_text: str) -> list[str]:
    issues: list[str] = []
    pages: dict[str, str] = {}
    titles: dict[str, list[str]] = {}
    descriptions: dict[str, list[str]] = {}

    for path in sorted(docs_dir.rglob("*.md")):
        relative = path.relative_to(docs_dir).as_posix()
        text = path.read_text(encoding="utf-8")
        frontmatter = _frontmatter(text)
        if frontmatter is None:
            issues.append(f"{relative}: missing or invalid frontmatter")
            continue

        permalink = frontmatter.get("permalink")
        if not isinstance(permalink, str) or not permalink.strip():
            issues.append(f"{relative}: missing string frontmatter permalink")
        else:
            normalized = _normalize_url(permalink)
            if normalized in pages:
                issues.append(
                    f"{relative}: duplicate permalink {normalized!r} "
                    f"(also {pages[normalized]})"
                )
            else:
                pages[normalized] = relative

        title = frontmatter.get("title")
        if not isinstance(title, str) or not title.strip():
            issues.append(f"{relative}: missing string frontmatter title")
        else:
            titles.setdefault(title.strip(), []).append(relative)

        description = frontmatter.get("description")
        if not isinstance(description, str) or not description.strip():
            issues.append(f"{relative}: missing string frontmatter description")
        else:
            descriptions.setdefault(description.strip(), []).append(relative)

    try:
        nav = yaml.safe_load(nav_text)
    except yaml.YAMLError as exc:
        return issues + [f"docs/_data/nav.yml: invalid YAML: {exc}"]

    entries: list[tuple[str, str]] = []

    def walk_nav(node) -> None:
        if isinstance(node, list):
            for item in node:
                walk_nav(item)
            return
        if not isinstance(node, dict):
            issues.append(f"nav: unexpected node {node!r}")
            return
        if "items" in node:
            if "url" in node:
                issues.append(f"nav: group {node.get('title')!r} has both url and items")
            else:
                walk_nav(node["items"])
            return
        url = node.get("url")
        if not isinstance(url, str) or not url.startswith("/"):
            issues.append(f"nav: entry {node.get('title')!r} has no absolute url")
            return
        title = node.get("title")
        if not isinstance(title, str) or not title.strip():
            issues.append(f"nav: entry for {url!r} has no title")
            return
        entries.append((title.strip(), _normalize_url(url)))

    if not isinstance(nav, list):
        issues.append("docs/_data/nav.yml: top level must be a list")
    else:
        walk_nav(nav)

    counts = Counter(url for _, url in entries)
    for url, count in sorted(counts.items()):
        if count > 1:
            issues.append(f"nav: url {url!r} appears {count} times")
    for _, url in entries:
        if url not in pages:
            issues.append(f"nav: entry {url!r} has no page in docs/")
    for permalink, relative in sorted(pages.items()):
        count = counts.get(permalink, 0)
        if count == 0:
            issues.append(
                f"{relative}: page {permalink!r} is missing from docs/_data/nav.yml"
            )
        elif count != 1:
            issues.append(
                f"{relative}: page {permalink!r} appears {count} times in nav"
            )

    for label, mapping in (("title", titles), ("description", descriptions)):
        for value, relatives in sorted(mapping.items()):
            if len(relatives) > 1:
                issues.append(
                    f"duplicate {label} {value!r}: {', '.join(sorted(relatives))}"
                )
    return issues


def test_docs_tree_matches_nav_and_has_unique_frontmatter():
    paths = sorted(DOCS.rglob("*.md"))
    assert paths
    issues = docs_tree_issues(DOCS, NAV.read_text(encoding="utf-8"))
    assert issues == [], "\n".join(issues)


def _write_page(docs_dir: Path, name: str, *, permalink: str, title: str, description: str):
    path = docs_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        "layout: default\n"
        f"permalink: {permalink}\n"
        f"title: {title}\n"
        f"description: {description}\n"
        "---\n"
        "body\n",
        encoding="utf-8",
    )


def _nav_yaml(*urls: str) -> str:
    lines = ["- title: Group", "  items:"]
    for url in urls:
        lines += [f"  - title: Page {url}", f"    url: {url}"]
    return "\n".join(lines) + "\n"


def test_docs_tree_checker_reports_nav_and_orphan_errors(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    _write_page(
        docs_dir, "a.md", permalink="/a", title="Alpha", description="First page."
    )
    _write_page(
        docs_dir, "b.md", permalink="/b", title="Beta", description="Second page."
    )
    nav = _nav_yaml("/a", "/a", "/missing")
    issues = docs_tree_issues(docs_dir, nav)
    assert any("url '/a' appears 2 times" in issue for issue in issues), issues
    assert any("entry '/missing' has no page" in issue for issue in issues), issues
    assert any("b.md: page" in issue and "missing from" in issue for issue in issues), issues


def test_docs_tree_checker_reports_frontmatter_and_duplicate_errors(tmp_path: Path):
    docs_dir = tmp_path / "docs"
    _write_page(
        docs_dir, "a.md", permalink="/a", title="Shared title", description="Same text."
    )
    _write_page(
        docs_dir,
        "b.md",
        permalink="/b",
        title="Shared title",
        description="Same text.",
    )
    (docs_dir / "c.md").write_text("---\nlayout: default\n---\nbody\n", encoding="utf-8")
    issues = docs_tree_issues(docs_dir, _nav_yaml("/a", "/b", "/c", "/d"))
    assert any("duplicate title 'Shared title'" in issue for issue in issues), issues
    assert any("duplicate description 'Same text.'" in issue for issue in issues), issues
    assert any("c.md: missing string frontmatter title" in issue for issue in issues), issues
    assert any(
        "c.md: missing string frontmatter description" in issue for issue in issues
    ), issues
    assert any("missing string frontmatter permalink" in issue for issue in issues), issues
    assert any("entry '/c' has no page" in issue for issue in issues), issues
    assert any("entry '/d' has no page" in issue for issue in issues), issues
