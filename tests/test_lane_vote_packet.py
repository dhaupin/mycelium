"""T52: the lane decision packet validates votes and maintainer decisions."""

from pathlib import Path

from experiments.lane_promotion_gate import evaluate
from experiments.lane_vote_packet import (
    ROLE_IDS,
    load,
    maintainer_decision_ready,
    maintainer_signoff_ready,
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


def test_packet_records_a_maintainer_decision_without_fake_voters():
    packet = load()
    assert packet["status"] == "decided"
    assert packet["votes"] == []
    assert packet["vote_count"] == 0
    assert packet["eligibility"]["roster"] == []
    assert packet["eligibility"]["synthetic_voters"] is False
    assert packet["binding"] is True
    assert packet["default_changed"] is False
    assert packet["decision"]["authority"] == "maintainer"
    assert packet["decision"]["community_vote"] is False
    assert packet["decision"]["result"] == "keep-e8.v1.d64.b8.q6.r5"
    assert quorum_met(packet) is False
    assert real_votes_ready(packet) is False
    assert maintainer_decision_ready(packet) is True
    assert maintainer_signoff_ready(packet) is True
    assert signoff_ready(packet) is False


def test_packet_opens_roster_collection_without_inventing_voters():
    packet = load()
    assert packet["eligibility"]["roster"] == []
    assert packet["eligibility"]["roster_status"] == "collecting"
    assert packet["eligibility"]["synthetic_voters"] is False
    assert packet["collection"]["roster_open"] is True
    assert packet["collection"]["ballots_open"] is False
    assert packet["decision"]["authority"] == "maintainer"
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []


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


def test_binding_cannot_be_claimed_without_a_decision():
    packet = {**load(), "decision": None, "binding": True}
    assert any("binding=true" in error for error in structure_errors(packet))


def test_unpublished_tally_must_be_zero():
    packet = load()
    packet["tally"]["counts"]["keep"] = 1
    assert any("not published" in error for error in structure_errors(packet))
    packet = load()
    packet["tally"]["result"] = "promote"
    assert any("result must be null" in error for error in structure_errors(packet))


def test_closed_packet_requires_a_published_tally():
    packet = {**load(), "status": "closed"}
    assert any("published tally" in error for error in structure_errors(packet))


def test_roster_status_and_recusal_types_are_checked():
    packet = load()
    packet["eligibility"]["roster_status"] = "filled"
    assert any("every seat filled" in error for error in structure_errors(packet))
    packet = load()
    packet["eligibility"]["roster"] = [
        {"voter_id": "alice", "role": "hobbyist", "coi": {"declared": True, "detail": "none", "recusal": "yes"}}
    ]
    assert any("coi.recusal" in error for error in structure_errors(packet))


def test_gate_reads_the_packet_not_the_simulation():
    report = evaluate()
    assert report["evidence"]["votes"] == "labs/data/lane_vote_packet.json"
    assert report["gates"]["real_votes"] is False
    assert report["gates"]["maintainer_decision"] is True
    assert report["gates"]["maintainer_signoff"] is True
    assert report["ready_for_binding"] is True
    assert report["binding"] is True
    assert report["default_changed"] is False


def test_promotion_doc_links_the_packet():
    text = (ROOT / "docs/PROMOTION.md").read_text(encoding="utf-8")
    assert "VOTES.md" in text
