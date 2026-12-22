"""The community page reads the committed snapshot and exposes the roster/ballot flow."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGES = ROOT / "web" / "src" / "pages"
PUBLIC = ROOT / "web" / "public"
SITE = ROOT / "site.config.js"


def _text(name: str) -> str:
    return (PAGES / name).read_text(encoding="utf-8")


def test_community_page_is_generated_and_reads_mycs3():
    source = _text("Community.jsx")
    assert "community-reader.mjs" in source
    assert "/data/community/community.manifest.json" in source
    assert "No voters, aliases," in source
    assert "bounded validation surface" in source
    assert "database runtime." in source
    assert "fetch(" not in source


def test_community_stage_copy_follows_the_snapshot():
    source = _text("Community.jsx")
    flow = _text("communityFlow.js")
    for needle in ("snapshotStage", "heroStageText", "snapshotBindingNote"):
        assert needle in source, needle
        assert f"export function {needle}" in flow, needle
    assert "Roster collection is open for a future four-seat community vote" not in source
    assert "Binding is true for the recorded maintainer decision" not in source
    for stage in ("rosterFull", "ballot", "tally", "decided", "closed"):
        assert stage in flow, stage
    assert "Binding is false while ballots are open" in flow
    assert "Binding is false for the published tally" in flow
    assert "export function flowSteps" in flow
    assert "flowSteps({ stage, roster, votes, tally })" in source
    assert "Waiting for the ballot window to close" not in source
    assert "STAGES.inconsistent" in flow
    assert "store.binding === true" in source
    assert "roster_recused" not in source


def test_community_page_has_roster_ballot_and_vote_flow():
    source = _text("Community.jsx")
    for needle in (
        "Roster",
        "Ballot",
        "Votes and tally",
        "validateNomination",
        "validateBallot",
        "Open nomination issue on GitHub",
        "Open ballot issue on GitHub",
        "lane_vote_collect roster-add",
        "lane_vote_collect ballot-add",
        "lane_vote_collect status",
    ):
        assert needle in source, needle
    flow = _text("communityFlow.js")
    for needle in ("validateNomination", "validateBallot", "ROLE_ORDER", "issues/new"):
        assert needle in flow, needle


def test_community_page_has_no_automatic_upload_control():
    source = _text("Community.jsx").lower()
    for forbidden in (
        "<form",
        'type="file"',
        "navigator.sendbeacon",
        "xmlhttprequest",
        "fetch(",
    ):
        assert forbidden not in source


def test_site_nav_links_community():
    root_site = SITE.read_text(encoding="utf-8")
    assert "{ label: 'Community', to: '/community', group: 'site' }" in root_site
    generated = (ROOT / "web" / "src" / "site.config.js").read_text(encoding="utf-8")
    assert '"label": "Community"' in generated
    assert '"to": "/community"' in generated


def test_community_artifacts_are_copied_to_the_site():
    base = PUBLIC / "data" / "community"
    pointer = json.loads((base / "community.manifest.json").read_text(encoding="utf-8"))
    snapshot = base / "community.mycs"
    assert pointer["snapshot"] == "community.mycs"
    assert snapshot.is_file()
    assert snapshot.stat().st_size == pointer["snapshot_bytes"]
    assert (base / "community_receipt.json").is_file()
    assert pointer["record_count"] == 26
