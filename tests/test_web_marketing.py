"""Marketing lanes are part of the site source contract."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
SITE = ROOT / "site.config.js"


def _text(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def test_home_names_the_product_and_the_three_audience_routes():
    home = _text("Home.jsx")
    assert "Three promises" in home
    assert "Proof, not vibes" in home
    assert "What is real" in home
    assert "Not yet" in home
    site = SITE.read_text(encoding="utf-8")
    for route in ("/hobbyist", "/developer", "/agent"):
        assert f"path: '{route}'" in site, route


def test_audience_pages_are_actionable_and_honest():
    for name, heading in (
        ("Hobbyist.jsx", "Search your own notes"),
        ("Developer.jsx", "Choose a lane"),
        ("Agent.jsx", "Machine-readable"),
    ):
        page = _text(name)
        assert heading in page, name
        assert "<h1" in page, name
        assert "btn" in page, name
        assert "<pre" in page, name
    assert "pip install mycelium-db" in _text("Developer.jsx")
    assert "cargo add mycelium-db" in _text("Developer.jsx")
    assert "git clone https://github.com/dhaupin/mycelium.git" in _text("Hobbyist.jsx")
    assert "pip install mycelium-db" in _text("Hobbyist.jsx")


def test_research_hub_links_the_geometry_and_store_proofs():
    research = _text("Research.jsx")
    for slug in (
        "/penrose",
        "/duoprism",
        "/600cell",
        "/24cell",
        "/d4",
        "/findings",
        "/succession",
        "/d4-store",
        "/lanes",
        "/lab",
    ):
        assert f"href: '{slug}'" in research, slug
    assert "What is verified" in research
    assert "What is still a first pass" in research


def test_footer_carries_the_org_and_registry_links():
    site = SITE.read_text(encoding="utf-8")
    footer = (ROOT / "web" / "src" / "components" / "Footer.jsx").read_text(encoding="utf-8")
    assert "Creadev" in site
    assert "site.npm" in footer
    assert "site.docs" in footer


def test_install_page_names_every_registry_and_the_source_path():
    install = _text("Install.jsx")
    assert "Install mycelium-db." in install
    for command in (
        "pip install mycelium-db",
        "npm install mycelium-db",
        "cargo add mycelium-db",
        "pip install mycelium-db-native",
        "git clone https://github.com/dhaupin/mycelium.git",
    ):
        assert command in install, command


def test_marketing_pages_name_the_live_registries():
    home = _text("Home.jsx")
    assert "mycelium-db" in home
    assert "npm" in home
    assert "PyPI" in home
    assert "crates.io" in home
    assert "pip install mycelium-db" in home
    assert "npm install mycelium-db" in _text("Developer.jsx")
    assert "cargo add mycelium-db" in _text("Developer.jsx")


def test_releases_page_names_the_tagged_release_and_is_linked():
    site = SITE.read_text(encoding="utf-8")
    releases = _text("Releases.jsx")
    assert "href: '/releases'" in site
    assert "0.2.0" in releases
    assert "v0.2.0" in releases
    assert "mycelium-db@0.2.0" in releases
    assert "mycelium-db==0.2.0" in releases
    assert "mycelium-db 0.2.0" in releases


def test_home_keeps_unshipped_features_out_of_the_product_claims():
    home = _text("Home.jsx")
    assert "Network shards, replication, or consensus" not in home
    assert "Not yet" in home


def test_scale_page_publishes_the_s2_table_and_its_caveats():
    scale = _text("Scale.jsx")
    assert "SIFT1M" in scale
    assert "FAISS" in scale
    assert "recall@10" in scale
    assert "s2_baselines.json" in scale
    assert "competitor-parity claim" in scale
    assert "cold" in scale
    assert "1.0 s for flat" in scale
