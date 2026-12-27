"""Docs pages and site routes stay linked from their menus."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _normalize(url: str) -> str:
    return "/" if url == "/" else "/" + url.strip("/")


def _array_body(text: str, marker: str) -> str:
    start = text.index(marker) + len(marker)
    depth = 1
    for index, char in enumerate(text[start:], start):
        if char == "[":
            depth += 1
        elif char == "]":
            depth -= 1
            if depth == 0:
                return text[start:index]
    raise AssertionError(f"unterminated array after {marker}")


def _internal_links(text: str) -> list[str]:
    return re.findall(r"(?:to|href):\s*'(/[^']*)'", text)


def test_every_docs_page_is_in_the_docs_menu():
    nav = (ROOT / "docs" / "_data" / "nav.yml").read_text(encoding="utf-8")
    menu = {
        _normalize(url.strip("\"'"))
        for url in re.findall(r"^\s+url:\s*(\S+)\s*$", nav, re.M)
    }
    pages = {}
    for path in sorted((ROOT / "docs").rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        match = re.search(r"^permalink:\s*(\S+)", text, re.M)
        if match:
            pages[_normalize(match.group(1).strip("\"'"))] = path.relative_to(ROOT).as_posix()
    assert pages
    assert sorted(set(pages) - menu) == []
    assert sorted(menu - set(pages)) == []


def test_every_site_route_is_in_the_menu():
    site = (ROOT / "site.config.js").read_text(encoding="utf-8")
    routes = re.findall(r"path:\s*'([^']+)'", _array_body(site, "routes: ["))
    menu = _internal_links(_array_body(site, "nav: ["))
    menu += _internal_links(_array_body(site, "footerExtras: ["))
    menu += _internal_links(
        (ROOT / "web" / "src" / "pages" / "nav.js").read_text(encoding="utf-8")
    )
    assert routes
    assert sorted(set(routes) - set(menu)) == []
    assert sorted(set(menu) - set(routes)) == []
