"""Source wiring for the marketing lanes.

The baked-content checks live in ``packs/public/mycelium-content`` and run
through poststruct. These tests keep the source wiring that a built-tree audit
cannot prove: route configuration, imports, docs layout, and stale source copy.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
SITE = ROOT / "site.config.js"


def _text(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def test_audience_routes_are_configured():
    site = SITE.read_text(encoding="utf-8")
    for route in ("/hobbyist", "/developer", "/agent"):
        assert f"path: '{route}'" in site, route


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


def test_docs_sidebar_links_back_to_the_site():
    layout = (ROOT / "docs" / "_layouts" / "default.html").read_text(encoding="utf-8")
    assert "Back to {{ site.site_url | remove: 'https://' }}" in layout
    assert 'href="{{ site.site_url }}"' in layout


def test_releases_page_reads_the_generated_ledger():
    site = SITE.read_text(encoding="utf-8")
    releases = _text("Releases.jsx")
    assert "path: '/releases'" in site
    assert "from '../data/releases.json'" in releases
    assert "releases.local_version" in releases
    assert "releases.registries" in releases
    assert "release ledger" in releases
    assert "changelog entries" in releases


def test_root_and_docs_do_not_reintroduce_stale_claims():
    paths = [
        ROOT / "README.md",
        ROOT / "HUMANS.md",
        ROOT / "LEGAL.md",
        ROOT / "SECURITY.md",
        ROOT / "DEPLOY.md",
        ROOT / "AGENTS.md",
        ROOT / "site.config.js",
        ROOT / "docs" / "index.md",
        ROOT / "docs" / "AUDIT.md",
        ROOT / "docs" / "BENCHMARK.md",
        ROOT / "docs" / "CODECS.md",
        ROOT / "experiments" / "web_marketing.py",
    ]
    stale = (
        "890 Python",
        "894 Python",
        "23 skipped",
        "read-only PostgreSQL-wire",
        "web/dist/community.html",
        "web/dist/bench.html",
        "13 files",
        "ready to promote",
        "918-document",
        "1.4.1",
        "ten family apps",
        "MYCS4 is the planned generic container",
        "Not real yet: network shards, replication",
        "0.1.x",
        "0.2.0",
        "0.3.0",
        "nothing hidden",
        "no tracking",
        "ten minutes",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for phrase in stale:
            assert phrase not in text, f"{path.name}: {phrase}"


def test_docs_shell_keeps_the_static_bestiary_default():
    layout = (ROOT / "docs" / "_layouts" / "default.html").read_text(encoding="utf-8")
    config = (ROOT / "docs" / "_config.yml").read_text(encoding="utf-8")
    assert 'data-theme="{{ site.default_mode | default: \'light\' }}"' in layout
    assert 'data-scheme="{{ site.default_scheme | default: \'petrol\' }}"' in layout
    assert 'data-schemes="{{ site.schemes | join: \' \' }}"' in layout
    assert "/assets/site.css" in layout
    assert "default_scheme: bestiary" in config
    assert "schemes: [bestiary, golden, jade, petrol]" in config
    assert "org_name: Creadev.org" in config
    assert "org_url: https://creadev.org" in config
