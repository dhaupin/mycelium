"""The built coreforge tree keeps the document and static-host contract.

The output is generated, not committed, so these run after ``npm run build``.
The Python-only CI lane skips them; the ``web`` job builds the tree and runs
this file against the bytes that ship.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web" / "dist"

pytestmark = pytest.mark.skipif(
    not (WEB / "index.html").is_file(),
    reason="run `npm run build` to produce web/dist",
)

PAGES = sorted(
    [WEB / "index.html", *WEB.glob("*/index.html")],
    key=lambda path: path.relative_to(WEB),
)


def page_id(path: Path) -> str:
    relative = path.relative_to(WEB)
    return "index" if relative == Path("index.html") else str(relative.parent)


@pytest.mark.parametrize("page", PAGES, ids=page_id)
def test_each_page_has_the_document_contract(page: Path):
    html = page.read_text(encoding="utf-8")
    assert re.search(r'<html[^>]+lang="en"', html), "no lang"
    assert re.search(r'<meta name="viewport"', html), "no viewport"
    assert re.search(r'<a [^>]*href="#main"', html), "no skip link"
    assert re.search(r'id="main"', html), "no main landmark"
    assert re.search(r"<title>[^<]{10,}</title>", html), "no title"
    desc = re.search(r'<meta name="description" content="([^"]+)"', html)
    assert desc, "no description"
    assert 70 <= len(desc.group(1)) <= 165, f"description {len(desc.group(1))} chars"
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', html)
    assert canon and canon.group(1).startswith("https://mycelium.creadev.org"), "bad canonical"
    for prop in ("og:title", "og:description", "og:url", "og:image", "og:type", "og:site_name"):
        assert f'property="{prop}"' in html, f"missing {prop}"
    for name in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        assert f'name="{name}"' in html, f"missing {name}"
    ld = re.search(r'<script type="application/ld\+json">\s*(\{.*?\})\s*</script>', html, re.S)
    assert ld, "no JSON-LD"
    node = json.loads(ld.group(1))
    assert node.get("@context") == "https://schema.org"
    assert node.get("@type") or node.get("@graph")
    assert len(re.findall(r"<h1[ >]", html)) == 1, "want exactly one h1"


def test_page_count_covers_the_route_table():
    assert len(PAGES) >= 27, [str(page.relative_to(WEB)) for page in PAGES]


def test_404_is_noindex():
    html = (WEB / "404.html").read_text(encoding="utf-8")
    assert re.search(r'<meta name="robots" content="noindex', html)


def test_robots_points_at_the_sitemap():
    robots = (WEB / "robots.txt").read_text(encoding="utf-8")
    assert "User-agent: *" in robots
    assert "Sitemap: https://mycelium.creadev.org/sitemap.xml" in robots


def test_sitemap_lists_every_page_once():
    sitemap = (WEB / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>([^<]+)</loc>", sitemap)
    assert len(locs) == len(PAGES), (len(locs), len(PAGES))
    assert len(set(locs)) == len(locs), "duplicate loc"
    assert not any(u.endswith("/404") for u in locs)
    assert all(u.startswith("https://mycelium.creadev.org") for u in locs)
    assert all("<lastmod>" in row for row in sitemap.split("<url>")[1:])


def test_routes_keep_static_requests_off_functions():
    routes = json.loads((WEB / "_routes.json").read_text(encoding="utf-8"))
    assert routes["version"] == 1
    assert routes["include"] == ["/api/*"]
    assert routes["exclude"] == []


def test_headers_ship_the_security_baseline():
    headers = (WEB / "_headers").read_text(encoding="utf-8")
    for line in (
        "Content-Security-Policy:",
        "X-Frame-Options: DENY",
        "Strict-Transport-Security:",
        "X-Content-Type-Options: nosniff",
        "Referrer-Policy:",
        "Permissions-Policy:",
    ):
        assert line in headers, line
    assert "worker-src 'self'" in headers, "the lab's module Worker needs it"
    assert "connect-src 'self' https:" in headers, "HTTPS shard fallbacks stay reachable"
    assert "Access-Control-Allow-Origin: *" in headers, "public data/API CORS"


def test_legacy_redirects_ship_without_a_host_redirect():
    redirects = (WEB / "_redirects").read_text(encoding="utf-8")
    assert "/index.html / 301" in redirects
    assert "/penrose.html /penrose 301" in redirects
    assert "mycelium.creadev.org" not in redirects
    assert "mycelium-pub.pages.dev" not in redirects


def test_task_manifest_ships_with_the_site():
    task = json.loads((WEB / "task-manifest.json").read_text(encoding="utf-8"))
    assert task["schema"] == "mycelium-lane-task@1"
    assert task["task_id"] == "local-synthetic-56"
    assert task["enabled"] is True
    assert task["network"] is False
    assert task["manifest_version"] == "1"
    assert len(task["manifest_sha256"]) == 64
    assert len(task["lanes"]) == 56


def test_host_policy_names_both_hosts_without_redirect():
    policy = json.loads((WEB / "host-policy.json").read_text(encoding="utf-8"))
    assert policy["schema"] == "mycelium-host-policy@1"
    assert policy["canonical"] == "https://mycelium.creadev.org"
    assert policy["direct_origin"] == "https://mycelium-pub.pages.dev"
    assert policy["host_redirect"] is False
    assert policy["canonical_metadata_only"] is True
    assert policy["shards"]["url_style"] == "relative"
    assert policy["shards"]["fallback"] == policy["direct_origin"]


def test_og_card_is_a_1200x630_png():
    data = (WEB / "og-image.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1200, 630)


def _resolves(page: Path, href: str) -> bool:
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc or parsed.path.startswith("/api/"):
        return True
    path = parsed.path
    if not path:
        return True
    if path.startswith("/"):
        candidate = WEB / path.lstrip("/")
    else:
        candidate = page.parent / path
    if candidate.is_file():
        return True
    if candidate.is_dir() and (candidate / "index.html").is_file():
        return True
    if not candidate.suffix and (candidate / "index.html").is_file():
        return True
    return False


def test_internal_links_resolve():
    broken = []
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        for href in re.findall(r'href=["\']([^"\']+)["\']', html):
            if href.startswith(("http", "#", "mailto:", "data:", "tel:")):
                continue
            if not _resolves(page, href):
                broken.append((page_id(page), href))
    assert not broken, broken


def _docs_permalinks() -> set[str]:
    permalinks = set()
    for source in (ROOT / "docs").glob("*.md"):
        match = re.search(r"^permalink:\s*(\S+)", source.read_text(encoding="utf-8"), re.M)
        if match:
            permalinks.add(match.group(1).strip("/"))
    return permalinks


def test_docs_links_resolve_to_a_docs_page():
    permalinks = _docs_permalinks()
    broken = []
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        for href in re.findall(r'href=["\']([^"\']+)["\']', html):
            parsed = urlsplit(href)
            if parsed.netloc != "docs.creadev.org" or not parsed.path.startswith("/mycelium"):
                continue
            slug = parsed.path[len("/mycelium"):].strip("/")
            if slug not in permalinks:
                broken.append((page_id(page), href))
    assert not broken, broken


def test_releases_page_reads_the_generated_ledger():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    html = (WEB / "releases" / "index.html").read_text(encoding="utf-8")
    assert f"{package['version']} release ledger" in html
    for project in ("mycelium-db", "mycelium-db-native"):
        assert project in html
    assert "Registry snapshot" in html
    assert "changelog entries" in html
    assert "SLSA provenance attestation" not in html


def test_pages_load_the_generated_theme_boot():
    boot = (ROOT / "web" / "public" / "theme-boot.js").read_text(encoding="utf-8")
    assert "var fallback = 'bestiary'" in boot
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        assert "theme-boot.js" in html
        assert "theme-default.js" not in html


def test_footer_credits_creadev_and_lists_the_suite():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert re.search(r"©.*Creadev\.org", html)
    assert 'href="https://creadev.org"' in html
    assert html.count('class="apps-menu__link"') == 20
