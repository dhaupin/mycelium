"""Static contract files that will ship from ``web/public``."""

from __future__ import annotations

import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"


def test_public_headers_keep_the_security_baseline_and_cross_origin_data():
    headers = (PUBLIC / "_headers").read_text(encoding="utf-8")
    for line in (
        "Content-Security-Policy:",
        "X-Frame-Options: DENY",
        "Strict-Transport-Security:",
        "X-Content-Type-Options: nosniff",
        "Referrer-Policy:",
        "Permissions-Policy:",
        "worker-src 'self'",
        "Cross-Origin-Resource-Policy: cross-origin",
    ):
        assert line in headers, line


def test_public_routes_limit_functions_to_api():
    routes = json.loads((PUBLIC / "_routes.json").read_text(encoding="utf-8"))
    assert routes == {"version": 1, "include": ["/api/*"], "exclude": []}


def test_legacy_html_routes_redirect_without_a_host_redirect():
    redirects = (PUBLIC / "_redirects").read_text(encoding="utf-8")
    for old, new in (
        ("/index.html", "/"),
        ("/og.png", "/og-image.png"),
        ("/install.html", "/install"),
        ("/lanes.html", "/lanes"),
        ("/community.html", "/community"),
        ("/bench.html", "/bench"),
        ("/penrose.html", "/penrose"),
        ("/compare120.html", "/compare120"),
    ):
        assert f"{old} {new} 301" in redirects
    assert "mycelium.creadev.org" not in redirects
    assert "mycelium-pub.pages.dev" not in redirects


def test_public_og_card_is_a_1200x630_png():
    data = (PUBLIC / "og-image.png").read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1200, 630)


def test_public_host_policy_names_both_hosts_without_redirect():
    policy = json.loads((PUBLIC / "host-policy.json").read_text(encoding="utf-8"))
    assert policy["canonical"] == "https://mycelium.creadev.org"
    assert policy["direct_origin"] == "https://mycelium-pub.pages.dev"
    assert policy["host_redirect"] is False
    assert policy["shards"]["url_style"] == "relative"
