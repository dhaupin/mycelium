"""Static-host and source-adjacent checks for the built coreforge tree.

Poststruct owns the baked document, link, sitemap, and prose contract. The
checks here cover the static-host files, route metadata, and docs URLs that
poststruct does not own. The output is generated, so these run after
``npm run build``; the Python-only CI lane skips them.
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


def test_page_count_covers_the_route_table():
    assert len(PAGES) >= 27, [str(page.relative_to(WEB)) for page in PAGES]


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


def test_lanes_page_prerenders_the_live_frame_and_ships_its_data():
    html = (WEB / "lanes" / "index.html").read_text(encoding="utf-8")
    frame = json.loads((WEB / "data" / "live-frame.json").read_text(encoding="utf-8"))
    lanes = frame["frames"]["lanes"]
    assert 'data-pre-island="live-frame"' in html
    assert 'data-live-frame="lanes"' in html
    for column in lanes["columns"]:
        assert f">{column}</th>" in html, column
    for row in lanes["rows"]:
        for cell in row["cells"]:
            assert cell in html, cell
    assert lanes["scope"] in html
    assert "labs/data/lane_real_report.json" in html


def test_community_link_ships_in_the_site_nav():
    for relative in ("index.html", "lanes/index.html", "community/index.html"):
        html = (WEB / relative).read_text(encoding="utf-8")
        assert 'href="/community"' in html, relative
    community = (WEB / "community" / "index.html").read_text(encoding="utf-8")
    assert "The store is the source of truth." in community
    assert "No voters, aliases," in community


def test_colony_view_and_local_haul_progress_ship_in_the_built_site():
    home = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'href="/colony"' in home, "the site menu links the colony view"
    pools = (WEB / "pools" / "index.html").read_text(encoding="utf-8")
    assert "Your haul in this browser" in pools
    assert 'id="haul-folder"' in pools
    assert "webkitdirectory" in pools
    assert "forage pools --dir" in pools
    assert 'href="/colony"' in pools
    colony = (WEB / "colony" / "index.html").read_text(encoding="utf-8")
    assert "It is a view, not an authority." in colony
    assert 'id="colony-token"' in colony
    assert 'type="password"' in colony
    assert "mycelium-sync.creadev.org" in colony
    assert 'data-testid="colony-roster"' not in colony, "the roster renders only after a read or join"
    assert "forage devices" in colony


def test_theme_boot_source_keeps_the_bestiary_fallback():
    boot = (ROOT / "web" / "public" / "theme-boot.js").read_text(encoding="utf-8")
    assert "var fallback = 'bestiary'" in boot


def test_theme_query_override_ships_before_first_paint():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "params.get('theme')" in html
    assert "el.dataset.theme = theme" in html
