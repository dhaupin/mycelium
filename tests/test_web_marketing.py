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
    assert "Three properties" in home
    assert "Measured holdout" in home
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
    assert "Creadev.org" in site
    assert "https://creadev.org" in site
    assert "© {year}" in footer
    assert "site.npm" in footer
    assert "site.docs" in footer


def test_suite_launcher_lists_the_full_creadev_family():
    site = SITE.read_text(encoding="utf-8")
    for app_id in (
        "vant",
        "coreforge",
        "monoforge",
        "crashtest",
        "eyestruct",
        "poststruct",
        "govstruct",
        "memstruct",
        "gamestruct",
        "prestruct",
        "freestruct",
        "gistory",
        "stegoframe",
        "audithole",
        "migrare",
        "packstruct",
        "creadev",
        "synmergia",
        "tresridge",
        "railyard",
    ):
        assert f"id: '{app_id}'" in site, app_id
    assert site.count("order:") == 20


def test_docs_sidebar_links_back_to_the_site():
    layout = (ROOT / "docs" / "_layouts" / "default.html").read_text(encoding="utf-8")
    assert "Back to mycelium.creadev.org" in layout
    assert 'href="{{ site.site_url }}"' in layout


def test_agent_page_documents_every_exit_code():
    agent = _text("Agent.jsx")
    for code in ("'0'", "'2'", "'3'", "'4'", "'5'"):
        assert code in agent, code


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


def test_releases_page_reads_the_generated_ledger():
    site = SITE.read_text(encoding="utf-8")
    releases = _text("Releases.jsx")
    assert "path: '/releases'" in site
    assert "from '../data/releases.json'" in releases
    assert "releases.local_version" in releases
    assert "releases.registries" in releases
    assert "release ledger" in releases
    assert "changelog entries" in releases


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


def test_marketing_copy_drops_unqualified_time_and_tracking_claims():
    home = _text("Home.jsx")
    site = SITE.read_text(encoding="utf-8")
    assert "ten minutes" not in home
    assert "918-document" not in home
    assert "no tracking" not in site
    assert "nothing hidden" not in site
    assert "replication, or consensus" not in home


def test_legal_pages_are_filled_and_describe_real_handling():
    privacy = _text("Privacy.jsx")
    terms = _text("Terms.jsx")
    assert "legal placeholder" not in privacy
    assert "legal placeholder" not in terms
    assert "localStorage" in privacy
    assert "Cloudflare Zaraz" in privacy
    assert "Google Analytics 4" in privacy
    assert "GA4" in privacy
    assert "30-day" in privacy
    assert "cookie-consent" in privacy
    assert "MIT" in terms
    assert "Mycelium Network" in terms
    assert "MyceliumDB" in terms
    assert "NOAA" in terms
    assert "not an offer" in terms
    assert "availability guarantee" in terms
    site = SITE.read_text(encoding="utf-8")
    assert "Cloudflare Zaraz and Google Analytics 4" in site
    assert "Terms for this independent site" in site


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
        "23 skipped",
        "ready to promote",
        "918-document",
        "1.4.1",
        "ten family apps",
        "MYCS4 is the planned generic container",
        "Not real yet: network shards, replication",
        "0.1.x",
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
