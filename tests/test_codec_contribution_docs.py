"""The codec/lane contributor path is one guide and every entry point links it."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

GUIDE = ROOT / "docs" / "CODEC_PROPOSALS.md"
LANE_TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "lane_result.md"
CODEC_TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "codec_proposal.md"

ENTRY_POINTS = (
    "AGENTS.md",
    "HUMANS.md",
    "CONTRIBUTING.md",
    "README.md",
    "labs/PRD_INDEX.md",
    "labs/CODEC_SEARCH.md",
    "labs/USER_FLOWS.md",
    "labs/LANE_DEFAULT.md",
    "docs/CODECS.md",
    "docs/ALGORITHMS.md",
    "docs/LANES.md",
    "docs/PROMOTION.md",
    "docs/COMMUNITY.md",
    "docs/index.md",
    "docs/SUBAGENTS.md",
    ".agents/agents/mycelium-lane-scout.md",
    ".github/ISSUE_TEMPLATE/codec_proposal.md",
    ".github/ISSUE_TEMPLATE/lane_result.md",
    "docs/_data/nav.yml",
    "web/src/pages/Lanes.jsx",
    "web/src/pages/Community.jsx",
    "web/src/pages/Developer.jsx",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_codec_guide_is_the_canonical_two_track_walkthrough():
    guide = _text(GUIDE)
    assert "permalink: codec-proposals" in guide
    assert "## Pick your track" in guide
    assert "Track A: test a lane on a registered codec" in guide
    assert "Track B: propose a new codec, kernel, transform, or fit" in guide
    for needle in (
        "python -m experiments.lane_worker",
        "--lane e8.v1.d64.b8.q7.r5",
        "--output /tmp/lane-result.json",
        "python -m experiments.lane_submit --result /tmp/lane-result.json",
        "python -m experiments.algo_arena --check-submission /tmp/proposal.json",
        "labs/data/algo_submission_example.json",
        "lane_result.md",
        "codec_proposal.md",
        "docs/CODECS.md",
        "docs/ALGORITHMS.md",
        "labs/CODEC_SEARCH.md",
    ):
        assert needle in guide, needle
    assert "A JSON file never runs code." in guide
    assert "do not invent" in guide
    assert "Negative results stay" in guide
    assert "packed-residual-e8" in guide


def test_lane_result_template_names_the_worker_check_and_schema():
    template = _text(LANE_TEMPLATE)
    assert "name: Lane result" in template
    for needle in (
        "docs/CODEC_PROPOSALS.md",
        "codec proposal template",
        "mycelium-lane-submission@1",
        "labs/data/lane_submission.schema.json",
        "experiments.lane_worker",
        "experiments.lane_submit",
        "data only",
    ):
        assert needle in template, needle


def test_every_entry_point_points_to_the_codec_guide():
    for relative in ENTRY_POINTS:
        text = _text(ROOT / relative)
        assert "codec-proposals" in text or "CODEC_PROPOSALS.md" in text, relative


def test_nav_has_the_codec_guide():
    nav = _text(ROOT / "docs" / "_data" / "nav.yml")
    assert "url: /codec-proposals" in nav
    assert "title: Find and submit a codec" in nav


def test_codec_proposal_template_points_to_guide_and_lane_track():
    template = _text(CODEC_TEMPLATE)
    assert "docs/CODEC_PROPOSALS.md" in template
    assert "lane result template" in template
    assert (
        "https://github.com/dhaupin/mycelium/blob/main/.github/ISSUE_TEMPLATE/lane_result.md"
        in template
    )


def test_legacy_leaderboard_uses_the_docs_base_url():
    builder = _text(ROOT / "experiments" / "build_web.py")
    assert "https://docs.creadev.org/mycelium/codec-proposals" in builder
    assert "https://mycelium.creadev.org/codec-proposals" not in builder
