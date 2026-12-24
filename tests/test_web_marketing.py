"""Source wiring for the marketing lanes.

The baked-content checks live in ``packs/public/mycelium-content`` and run
through poststruct. These tests keep the source wiring that a built-tree audit
cannot prove: route configuration, imports, docs layout, and stale source copy.
"""

from __future__ import annotations

import json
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
    assert "What is still open" in research


def test_lanes_page_renders_the_live_frame_island():
    islands = (ROOT / "web" / "src" / "AppIslands.jsx").read_text(encoding="utf-8")
    lanes = _text("Lanes.jsx")
    component = (ROOT / "web" / "src" / "components" / "LiveFrame.jsx").read_text(
        encoding="utf-8"
    )
    frame = json.loads(
        (ROOT / "web" / "public" / "data" / "live-frame.json").read_text(encoding="utf-8")
    )
    assert "'live-frame': LiveFrameIsland" in islands
    assert "from '../../public/data/live-frame.json'" in lanes
    assert 'data-pre-island="live-frame"' in lanes
    assert "<LaneFrame payload={liveFrame} />" in lanes
    assert "'/data/live-frame.json'" in component
    assert "useLocation" in lanes
    assert "scrollIntoView" in lanes
    assert "payload.schema !== 'mycelium-live-frame@1'" in component
    assert frame["schema"] == "mycelium-live-frame@1"
    assert frame["frames"]["lanes"]["rows"]


def test_docs_sidebar_links_back_to_the_site():
    layout = (ROOT / "docs" / "_layouts" / "default.html").read_text(encoding="utf-8")
    assert '<a href="{{ site.site_url }}">Web</a>' in layout
    assert 'href="{{ site.site_url }}"' in layout


def test_releases_page_reads_the_generated_ledger():
    site = SITE.read_text(encoding="utf-8")
    releases = _text("Releases.jsx")
    assert "path: '/releases'" in site
    assert "from '../data/releases_ui.json'" in releases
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
        ROOT / "docs" / "LANES.md",
        ROOT / "docs" / "SQL.md",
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
        "93 B per 64D E8 code",
        "bytes / 64D vector",
        "real holdout recall@10",
        "packed-d4 6-bit",
        "packed-e8 7+5",
        "| `packed-d4` 6-bit | 48 B | 92.9% | smallest code |",
        "| `packed-residual-e8` 6+5 | 93 B | 96.8% | default |",
        "| `packed-e8` 7+5 | 101 B | 97.4% | accuracy lane |",
        "251.6 ms",
        "384.5 ms",
        "to 4.62 ms",
        "to 0.047 ms",
        "251.6 -> 4.62 ms",
        "384.5 -> 0.047 ms",
    )
    for path in paths:
        text = path.read_text(encoding="utf-8")
        for phrase in stale:
            assert phrase not in text, f"{path.name}: {phrase}"


def test_home_points_to_the_live_frame_instead_of_typed_holdout_rows():
    home = _text("Home.jsx")
    legacy = (ROOT / "experiments" / "web_marketing.py").read_text(encoding="utf-8")
    pack = (ROOT / "packs" / "public" / "mycelium-content" / "index.mjs").read_text(
        encoding="utf-8"
    )
    removed = (
        "93 B per 64D E8 code",
        "bytes / 64D vector",
        "real holdout recall@10",
        "packed-d4 6-bit",
        "packed-e8 7+5",
    )
    for text in (home, legacy):
        assert "/lanes" in text
        assert "/data/live-frame.json" in text
        for phrase in removed:
            assert phrase not in text, phrase
    for phrase in removed:
        assert f"'{phrase}'" in pack, phrase
    assert "<b>93 B</b>" not in legacy


def test_submission_pages_point_to_codec_and_lane_paths():
    lanes = _text("Lanes.jsx")
    community = _text("Community.jsx")
    developer = _text("Developer.jsx")
    for needle in (
        "python -m experiments.lane_worker --lane",
        "python -m experiments.lane_submit --result",
        "--check-submission",
        "/data/algo_submission_example.json",
        "issues/new?template=codec_proposal.md",
        "issues/new?template=lane_result.md",
        "docs.url}/codec-proposals",
        "docs.url}/algorithms",
        "docs.url}/codecs",
    ):
        assert needle in lanes, needle
    assert "issues/new?template=codec_proposal.md" in community
    assert "issues/new?template=lane_result.md" in community
    assert '<Link className="btn btn-ghost" to="/lanes">' in community
    assert "docs.url}/codecs#submit-a-codec" in community
    assert "docs.url}/algorithms" in community
    assert "docs.url}/codec-proposals" in community
    assert "docs.url}/codec-proposals" in developer
    assert "--check-submission" in developer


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
