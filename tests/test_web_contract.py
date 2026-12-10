"""The committed site keeps the contract the family's audits check.

The output is generated and committed, so these run against ``web/dist`` as it
ships rather than rebuilding: a contract that only holds after a build is not
the contract the deploy has.
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web" / "dist"
PAGES = sorted(p for p in WEB.glob("*.html") if p.name != "404.html")


def test_pages_exist():
    assert len(PAGES) >= 14, [p.name for p in PAGES]


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_each_page_has_the_document_contract(page: Path):
    html = page.read_text(encoding="utf-8")
    assert re.search(r'<html[^>]+lang="en"', html), "no lang"
    assert re.search(r'<meta name="viewport"', html), "no viewport"
    assert re.search(r'<a [^>]*href="#main"', html), "no skip link"
    assert re.search(r'id="main"', html), "no main landmark"
    assert re.search(r'<title>[^<]{10,}</title>', html), "no title"
    desc = re.search(r'<meta name="description" content="([^"]+)"', html)
    assert desc, "no description"
    assert 70 <= len(desc.group(1)) <= 165, f"description {len(desc.group(1))} chars"
    canon = re.search(r'<link rel="canonical" href="([^"]+)"', html)
    assert canon and canon.group(1).startswith("https://mycelium.creadev.org/"), "bad canonical"
    for prop in ("og:title", "og:description", "og:url", "og:image", "og:type", "og:site_name"):
        assert f'property="{prop}"' in html, f"missing {prop}"
    for name in ("twitter:card", "twitter:title", "twitter:description", "twitter:image"):
        assert f'name="{name}"' in html, f"missing {name}"
    ld = re.search(
        r'<script type="application/ld\+json">(\{.*?\})</script>', html, re.S
    )
    assert ld, "no JSON-LD"
    node = json.loads(ld.group(1))
    assert node.get("@context") == "https://schema.org" and node.get("@type")
    assert len(re.findall(r"<h1[ >]", html)) == 1, "want exactly one h1"


def test_404_is_noindex_and_uncanonical():
    html = (WEB / "404.html").read_text(encoding="utf-8")
    assert re.search(r'<meta name="robots" content="noindex"', html)
    assert 'rel="canonical"' not in html


def test_robots_points_at_the_sitemap():
    robots = (WEB / "robots.txt").read_text(encoding="utf-8")
    assert robots.startswith("User-agent: *")
    assert "Sitemap: https://mycelium.creadev.org/sitemap.xml" in robots


def test_sitemap_lists_every_page_once():
    sitemap = (WEB / "sitemap.xml").read_text(encoding="utf-8")
    locs = re.findall(r"<loc>([^<]+)</loc>", sitemap)
    assert len(locs) == len(PAGES), (len(locs), len(PAGES))
    assert len(set(locs)) == len(locs), "duplicate loc"
    assert not any(u.endswith("/404") for u in locs)
    assert all(u.startswith("https://mycelium.creadev.org/") for u in locs)
    assert all("<lastmod>" in row for row in sitemap.split("<url>")[1:])


def test_routes_keep_static_requests_off_functions():
    routes = json.loads((WEB / "_routes.json").read_text(encoding="utf-8"))
    assert routes["version"] == 1
    assert routes["include"] == ["/api/*"]
    assert routes["exclude"] == []


def test_headers_ship_the_security_baseline():
    headers = (WEB / "_headers").read_text(encoding="utf-8")
    for line in ("Content-Security-Policy:", "X-Frame-Options: DENY",
                 "Strict-Transport-Security:", "X-Content-Type-Options: nosniff",
                 "Referrer-Policy:", "Permissions-Policy:"):
        assert line in headers, line
    assert "worker-src 'self'" in headers, "the lab's module Worker needs it"
    assert "connect-src 'self' https:" in headers, "HTTPS shard fallbacks stay reachable"
    assert "Access-Control-Allow-Origin: *" in headers, "public data/API CORS"
    assert not (WEB / "_redirects").exists(), "no host redirect; direct origin is a fallback"


def test_task_manifest_ships_with_the_site():
    task = json.loads((WEB / "task-manifest.json").read_text(encoding="utf-8"))
    assert task["schema"] == "mycelium-lane-task@1"
    assert task["task_id"] == "local-synthetic-56"
    assert task["enabled"] is True
    assert task["network"] is False
    assert task["manifest_version"] == "1"
    assert len(task["manifest_sha256"]) == 64
    body = {key: value for key, value in task.items() if key != "manifest_sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(canonical).hexdigest() == task["manifest_sha256"]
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
    data = (WEB / "og.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1200, 630)


def test_internal_links_resolve():
    broken = []
    for page in PAGES:
        html = page.read_text(encoding="utf-8")
        for href in re.findall(r'href=["\']([^"\']+)["\']', html):
            if href.startswith(("http", "#", "mailto:", "data:")):
                continue
            # Pages serves /slug from slug.html (pretty URLs), so both resolve.
            rel = href.lstrip("/")
            if not (WEB / rel).exists() and not (WEB / f"{rel}.html").exists():
                broken.append((page.name, href))
    assert not broken, broken
