"""T52: real roster and ballot collection writes only explicit entries."""

from copy import deepcopy

import pytest

from experiments.lane_vote_collect import (
    CollectionError,
    add_ballot,
    add_roster,
    open_packet,
    record_maintainer_decision,
    status,
    tally_packet,
)
from experiments.lane_vote_packet import (
    ROLE_IDS,
    load,
    maintainer_decision_ready,
    real_votes_ready,
    signoff_ready,
    structure_errors,
    vote_errors,
)

KEEP = "keep-e8.v1.d64.b8.q6.r5"
PROMOTE = "promote-e8.v1.d64.b8.q7.r5"


def _packet():
    packet = deepcopy(load())
    packet["status"] = "awaiting-votes"
    packet["binding"] = False
    packet["default_changed"] = False
    packet.pop("decision", None)
    packet["votes"] = []
    packet["vote_count"] = 0
    packet["eligibility"]["roster"] = []
    packet["eligibility"]["roster_status"] = "collecting"
    packet["collection"] = {
        "roster_open": True,
        "ballots_open": False,
        "opened": "2026-12-16",
        "nomination_url": "https://github.com/dhaupin/mycelium/issues/119",
    }
    packet["signoff"] = {
        **packet["signoff"],
        "state": "missing",
        "maintainer": None,
        "release_maintainer": None,
    }
    packet["tally"] = {
        **packet["tally"],
        "state": "not-tallied",
        "quorum_met": False,
        "result": None,
    }
    return packet


def _fill(packet):
    for role in ROLE_IDS:
        add_roster(
            packet,
            f"{role}-voter",
            role,
            coi_detail="none",
        )
    return packet


def test_roster_collection_accepts_one_real_handle_per_role():
    packet = _fill(_packet())
    assert packet["status"] == "awaiting-votes"
    assert packet["eligibility"]["roster_status"] == "filled"
    assert [entry["role"] for entry in packet["eligibility"]["roster"]] == list(ROLE_IDS)
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []
    assert status(packet)["votes"] == 0


def test_duplicate_handle_and_full_role_are_refused():
    packet = _packet()
    add_roster(packet, "alice", "hobbyist", coi_detail="none")
    with pytest.raises(CollectionError, match="already on the roster"):
        add_roster(packet, "alice", "edge-maintainer", coi_detail="none")
    with pytest.raises(CollectionError, match="already has 1 seat"):
        add_roster(packet, "bob", "hobbyist", coi_detail="none")


def test_ballot_before_open_is_refused():
    packet = _fill(_packet())
    with pytest.raises(CollectionError, match="status=open"):
        add_ballot(
            packet,
            "hobbyist-voter",
            KEEP,
            0.8,
            "The extra bytes are not worth a default change.",
            coi_detail="none",
        )


def test_open_requires_all_four_seats():
    packet = _packet()
    add_roster(packet, "alice", "hobbyist", coi_detail="none")
    with pytest.raises(CollectionError, match="seats are empty"):
        open_packet(packet)
    assert packet["status"] == "awaiting-votes"


def test_full_cycle_tallies_but_stays_advisory():
    packet = _fill(_packet())
    open_packet(packet, opened="2026-12-16")
    assert packet["status"] == "open"
    assert packet["collection"]["ballots_open"] is True
    for role in ROLE_IDS:
        choice = KEEP if role == "accuracy-reviewer" else PROMOTE
        add_ballot(
            packet,
            f"{role}-voter",
            choice,
            0.8,
            f"{role} accepts the tradeoff after reading the evidence.",
            coi_detail="none",
        )
    tally = tally_packet(packet)
    assert tally["state"] == "published"
    assert tally["quorum_met"] is True
    assert tally["counts"] == {"keep": 1, "promote": 3, "abstain": 0}
    assert tally["result"] == "promote"
    assert packet["status"] == "closed"
    assert packet["binding"] is False
    assert packet["default_changed"] is False


def test_blocking_objection_blocks_promotion():
    packet = _fill(_packet())
    open_packet(packet)
    for role in ROLE_IDS:
        add_ballot(
            packet,
            f"{role}-voter",
            PROMOTE,
            0.8,
            f"{role} accepts the tradeoff after reading the evidence.",
            coi_detail="none",
            blocking_objection=role == "edge-maintainer",
            objection="The cold-start budget needs a separate measurement."
            if role == "edge-maintainer"
            else "",
        )
    assert tally_packet(packet)["result"] == "blocked"


def test_recusal_is_recorded_as_abstain():
    packet = _fill(_packet())
    open_packet(packet)
    add_ballot(
        packet,
        "accuracy-reviewer-voter",
        "abstain",
        1.0,
        "I authored the candidate lane, so I recuse.",
        coi_detail="authored the candidate lane",
        recusal=True,
    )
    assert packet["votes"][0]["coi"]["recusal"] is True
    assert vote_errors(packet) == []


def test_maintainer_decision_records_without_a_roster():
    packet = _packet()
    decision = record_maintainer_decision(
        packet,
        "dhaupin",
        KEEP,
        "No four-person real roster exists; keep the default.",
        signed_at="2026-12-16",
    )
    assert decision["authority"] == "maintainer"
    assert decision["result"] == KEEP
    assert packet["status"] == "decided"
    assert packet["binding"] is True
    assert packet["default_changed"] is False
    assert packet["collection"]["roster_open"] is False
    assert packet["collection"]["ballots_open"] is False
    assert maintainer_decision_ready(packet) is True
    assert real_votes_ready(packet) is False
    assert signoff_ready(packet) is False
    assert structure_errors(packet) == []


def test_maintainer_decision_cannot_override_ballots():
    packet = _fill(_packet())
    open_packet(packet)
    add_ballot(
        packet,
        "hobbyist-voter",
        KEEP,
        0.8,
        "The extra bytes are not worth a default change.",
        coi_detail="none",
    )
    with pytest.raises(CollectionError, match="cannot override"):
        record_maintainer_decision(
            packet,
            "dhaupin",
            KEEP,
            "Do not override recorded ballots.",
        )
