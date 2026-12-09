"""T52: the lane vote packet is a real-vote scaffold, not a ballot."""

from pathlib import Path

from experiments.lane_promotion_gate import evaluate
from experiments.lane_vote_packet import (
    ROLE_IDS,
    load,
    quorum_met,
    real_votes_ready,
    signoff_ready,
    structure_errors,
    vote_errors,
)

ROOT = Path(__file__).resolve().parent.parent


def test_packet_structure_is_valid():
    packet = load()
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []


def test_packet_is_awaiting_real_votes():
    packet = load()
    assert packet["status"] == "awaiting-votes"
    assert packet["votes"] == []
    assert packet["vote_count"] == 0
    assert packet["eligibility"]["roster"] == []
    assert packet["eligibility"]["synthetic_voters"] is False
    assert packet["binding"] is False
    assert packet["default_changed"] is False
    assert quorum_met(packet) is False
    assert real_votes_ready(packet) is False
    assert signoff_ready(packet) is False


def test_packet_defines_the_four_roles():
    packet = load()
    assert tuple(role["id"] for role in packet["roles"]) == ROLE_IDS
    for role in packet["roles"]:
        assert role["seats"] >= 1
        assert role["mandate"].strip()
        assert role["question"].strip()


def test_packet_has_a_keep_promote_abstain_ballot_and_coi():
    packet = load()
    assert [option["label"] for option in packet["ballot"]["options"]] == [
        "keep",
        "promote",
        "abstain",
    ]
    assert packet["conflict_of_interest"]["required"] is True
    rules = " ".join(packet["conflict_of_interest"]["rules"]).lower()
    assert "recusal" in rules
    assert "declared=false" in rules


def test_packet_evidence_paths_exist():
    packet = load()
    for name, rel in packet["evidence"].items():
        assert (ROOT / rel).exists(), name


def test_closed_packet_without_votes_is_not_ready():
    packet = {**load(), "status": "closed"}
    assert real_votes_ready(packet) is False


def test_binding_cannot_be_claimed_without_votes():
    packet = {**load(), "binding": True}
    assert any("binding=true" in error for error in structure_errors(packet))


def test_gate_reads_the_packet_not_the_simulation():
    report = evaluate()
    assert report["evidence"]["votes"] == "labs/data/lane_vote_packet.json"
    assert report["gates"]["real_votes"] is False
    assert report["gates"]["maintainer_signoff"] is False
    assert report["ready_for_binding"] is False
    assert report["binding"] is False
    assert report["default_changed"] is False


def test_promotion_doc_links_the_packet():
    text = (ROOT / "docs/PROMOTION.md").read_text(encoding="utf-8")
    assert "VOTES.md" in text
