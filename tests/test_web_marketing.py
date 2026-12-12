"""Marketing lanes are part of the committed site contract."""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web" / "dist"


def _text(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_home_names_the_three_audience_lanes():
    home = _text("index.html")
    for lane in ("hobbyist", "developer", "agent"):
        assert f'href="/{lane}"' in home, lane
        assert f'class="tag">{lane}' in home, lane
    assert "Three promises" in home
    assert "Proof, not vibes" in home
    assert "What is real" in home
    assert "Not yet" in home
    assert "<title>mycelium-db - compact vector codes for Python and Node</title>" in home


def test_audience_pages_are_actionable_and_honest():
    for name, heading in (
        ("hobbyist.html", "Search your own notes"),
        ("developer.html", "Choose a lane"),
        ("agent.html", "Machine-readable"),
    ):
        page = _text(name)
        assert heading in page, name
        assert len(re.findall(r"<h1[ >]", page)) == 1, name
        assert 'class="btn' in page, name
        assert "<pre><code>" in page, name
    assert "pip install mycelium-db" in _text("developer.html")
    assert "cargo add mycelium-db" in _text("developer.html")
    assert "From a checkout" in _text("hobbyist.html")
    assert "research preview" in _text("hobbyist.html")


def test_research_hub_links_the_geometry_and_store_proofs():
    research = _text("research.html")
    for slug in (
        "penrose",
        "duoprism",
        "600cell",
        "24cell",
        "d4",
        "findings",
        "succession",
        "d4-store",
        "lanes",
        "lab",
    ):
        assert f'href="/{slug}.html"' in research, slug
    assert "What is verified" in research
    assert "What is still a first pass" in research


def test_footer_carries_the_creadev_copyright_and_registries():
    home = _text("index.html")
    assert f"&copy; {date.today().year}" in home
    assert '<a href="https://creadev.org">Creadev.org</a>' in home
    assert (
        '<a href="https://github.com/dhaupin/mycelium/actions/workflows/test.yml">verify</a>'
        in home
    )
    for registry in (
        "https://www.npmjs.com/package/mycelium-db",
        "https://pypi.org/project/mycelium-db/",
        "https://crates.io/crates/mycelium-db",
    ):
        assert f'<a href="{registry}">' in home, registry


def test_nav_carries_a_github_icon_beside_the_burger():
    home = _text("index.html")
    assert 'class="nav-actions"' in home
    assert 'class="gh" href="https://github.com/dhaupin/mycelium"' in home
    assert 'aria-label="GitHub source"' in home
    assert '<svg viewBox="0 0 16 16"' in home
    assert 'class="pkgs" aria-label="package registries"' in home
    for registry in (
        "https://www.npmjs.com/package/mycelium-db",
        "https://pypi.org/project/mycelium-db/",
        "https://crates.io/crates/mycelium-db",
    ):
        assert registry in home, registry


def test_install_page_names_every_registry_and_the_source_path():
    install = _text("install.html")
    assert "<h1>Install mycelium-db.</h1>" in install
    for registry in (
        "https://www.npmjs.com/package/mycelium-db",
        "https://pypi.org/project/mycelium-db/",
        "https://crates.io/crates/mycelium-db",
    ):
        assert registry in install, registry
    for command in (
        "pip install mycelium-db",
        "npm install mycelium-db",
        "cargo add mycelium-db",
        "pip install mycelium-db-native",
        "git clone https://github.com/dhaupin/mycelium.git",
    ):
        assert command in install, command


def test_marketing_pages_name_the_live_registries():
    home = _text("index.html")
    assert "Registry installs on npm, PyPI, and crates.io at 0.2.0." in home
    assert "pip install mycelium-db" in home
    assert "npm install mycelium-db" in _text("developer.html")
    assert "cargo add mycelium-db" in _text("developer.html")


def test_releases_page_names_the_tagged_release_and_is_linked():
    home = _text("index.html")
    releases = _text("releases.html")
    assert 'href="/releases"' in home
    assert "<h1>Releases.</h1>" in releases
    assert "<code>0.2.0</code>" in releases
    assert "<code>v0.2.0</code>" in releases
    assert "mycelium-db@0.2.0" in releases
    assert "mycelium-db==0.2.0" in releases
    assert "mycelium-db 0.2.0" in releases


def test_home_does_not_call_shipped_replication_a_future_feature():
    home = _text("index.html")
    assert "Network shards, replication, or consensus" not in home
    assert "replication" in home
    assert "HTTP JSON API" in home


def test_scale_page_publishes_the_s2_table_and_its_caveats():
    scale = _text("scale.html")
    assert "<h1>Scale &amp; baselines</h1>" in scale
    assert "SIFT1M" in scale
    assert "FAISS" in scale
    assert "recall@10" in scale
    assert "s2_baselines.json" in scale
    assert "No competitor-parity claim" in scale
    assert "cold" in scale
    assert "1.0 s for flat" in scale
