"""T52: real roster and ballot collection writes only explicit entries."""

from copy import deepcopy

import pytest

from experiments.lane_vote_collect import (
    CollectionError,
    add_ballot,
    add_roster,
    open_packet,
    record_community_decision,
    record_maintainer_decision,
    record_signoff,
    status,
    tally_packet,
)
from experiments.lane_vote_packet import (
    ROLE_IDS,
    load,
    maintainer_decision_ready,
    quorum_met,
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
        "nomination_url": "https://github.com/dhaupin/mycelium/issues/new?template=lane_vote_nomination.md",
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


def test_committed_packet_accepts_roster_entries_without_fake_voters():
    packet = load()
    assert packet["status"] == "decided"
    assert packet["binding"] is True
    assert packet["eligibility"]["roster"] == []
    assert packet["eligibility"]["roster_status"] == "collecting"
    assert packet["collection"]["roster_open"] is True
    assert packet["collection"]["ballots_open"] is False
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []
    status_report = status(packet)
    assert status_report["roster"] == 0
    assert status_report["roster_open"] is True
    assert status_report["ballots_open"] is False


def test_roster_transition_from_decided_collection_opens_ballots_and_tallies():
    packet = _fill(deepcopy(load()))
    assert packet["status"] == "decided"
    assert packet["eligibility"]["roster_status"] == "filled"
    assert packet["decision"]["authority"] == "maintainer"
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []

    open_packet(packet, opened="2026-12-22")
    assert packet["status"] == "open"
    assert packet["binding"] is False
    assert packet["collection"]["roster_open"] is False
    assert packet["collection"]["ballots_open"] is True
    assert packet["collection"]["ballots_opened"] == "2026-12-22"
    assert packet["eligibility"]["roster_status"] == "fixed"
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []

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
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []

    tally = tally_packet(packet)
    assert tally["state"] == "published"
    assert tally["quorum_met"] is True
    assert tally["result"] == "promote"
    assert packet["status"] == "closed"
    assert packet["collection"]["ballots_open"] is False
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []


def test_roster_add_refused_when_roster_collection_is_closed():
    packet = deepcopy(load())
    packet["collection"]["roster_open"] = False
    with pytest.raises(CollectionError, match="roster is fixed"):
        add_roster(packet, "alice", "hobbyist", coi_detail="none")


def _fill_with_recusal(packet, recused_role):
    for role in ROLE_IDS:
        recused = role == recused_role
        add_roster(
            packet,
            f"{role}-voter",
            role,
            coi_detail="authored the candidate lane" if recused else "none",
            recusal=recused,
        )
    return packet


def test_roster_recusal_forces_abstain_and_excludes_quorum():
    packet = _fill_with_recusal(_packet(), "accuracy-reviewer")
    open_packet(packet, opened="2026-12-22")
    with pytest.raises(CollectionError, match="recorded as recused"):
        add_ballot(
            packet,
            "accuracy-reviewer-voter",
            PROMOTE,
            0.8,
            "I accepted the tradeoff without declaring the recusal.",
            coi_detail="authored the candidate lane",
        )
    assert packet["votes"] == []
    assert packet["vote_count"] == 0
    add_ballot(
        packet,
        "accuracy-reviewer-voter",
        "abstain",
        1.0,
        "I authored the candidate lane, so I recuse.",
        coi_detail="authored the candidate lane",
        recusal=True,
    )
    for role in ("hobbyist", "edge-maintainer", "release-maintainer"):
        add_ballot(
            packet,
            f"{role}-voter",
            PROMOTE,
            0.8,
            f"{role} accepts the tradeoff after reading the evidence.",
            coi_detail="none",
        )
    assert quorum_met(packet) is False
    tally = tally_packet(packet)
    assert tally["quorum_met"] is False
    assert tally["result"] == "no-quorum"

    hand_edited = deepcopy(packet)
    hand_edited["votes"][0]["coi"]["recusal"] = False
    hand_edited["votes"][0]["choice"] = PROMOTE
    assert any("recorded as recused" in error for error in vote_errors(hand_edited))


def test_ballot_role_must_match_the_roster_seat():
    packet = _fill(_packet())
    open_packet(packet)
    for role in ROLE_IDS:
        add_ballot(
            packet,
            f"{role}-voter",
            KEEP,
            0.8,
            f"{role} accepts the tradeoff after reading the evidence.",
            coi_detail="none",
        )
    assert quorum_met(packet) is True
    tampered = deepcopy(packet)
    tampered["votes"][0]["role"] = "edge-maintainer"
    assert any("roster seat" in error for error in vote_errors(tampered))
    assert quorum_met(tampered) is False


def test_ballot_requires_open_ballot_flag_and_keeps_packet_on_failure():
    packet = _fill(_packet())
    open_packet(packet)
    before = deepcopy(packet)
    with pytest.raises(CollectionError, match="blocking objection"):
        add_ballot(
            packet,
            "hobbyist-voter",
            KEEP,
            0.8,
            "The extra bytes are not worth a default change.",
            coi_detail="none",
            blocking_objection=True,
            objection=" ",
        )
    assert packet == before
    packet["collection"]["ballots_open"] = False
    with pytest.raises(CollectionError, match="ballots_open"):
        add_ballot(
            packet,
            "hobbyist-voter",
            KEEP,
            0.8,
            "The extra bytes are not worth a default change.",
            coi_detail="none",
        )
    assert packet["votes"] == []
    assert before["votes"] == []


def test_maintainer_decision_cannot_be_hand_edited_over_recorded_ballots():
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
    packet["status"] = "decided"
    packet["binding"] = True
    packet["collection"]["ballots_open"] = False
    packet["decision"] = {
        "authority": "maintainer",
        "decided_by": "dhaupin",
        "decided_at": "2026-12-23",
        "result": KEEP,
        "community_vote": False,
        "quorum_met": False,
        "basis": "hand-edited override",
    }
    errors = structure_errors(packet)
    assert any("must not override recorded ballots" in error for error in errors)
    assert maintainer_decision_ready(packet) is False


def test_maintainer_decision_cannot_override_open_ballot_or_full_roster():
    full = _fill(_packet())
    with pytest.raises(CollectionError, match="full roster"):
        record_maintainer_decision(full, "dhaupin", KEEP, "No ballot was opened.")
    assert full["status"] == "awaiting-votes"
    assert full.get("decision") is None
    assert full["binding"] is False

    open_packet(full)
    with pytest.raises(CollectionError, match="open ballot"):
        record_maintainer_decision(full, "dhaupin", KEEP, "Do not override an open ballot.")
    assert full["status"] == "open"
    assert full["binding"] is False
    assert full.get("decision") is None


def test_tally_must_match_the_recorded_votes():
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
        )
    tally_packet(packet)
    for field, value, needle in (
        ("counts", {"keep": 0, "promote": 99, "abstain": 0}, "counts"),
        ("result", "keep", "result"),
        ("quorum_met", False, "quorum_met"),
    ):
        tampered = deepcopy(packet)
        tampered["tally"][field] = value
        errors = structure_errors(tampered)
        assert any(needle in error for error in errors), (field, errors)

    reopened = deepcopy(packet)
    reopened["status"] = "open"
    assert any("open" in error for error in structure_errors(reopened))


def test_closed_status_requires_a_published_tally_and_open_a_full_roster():
    packet = _fill(_packet())
    packet["status"] = "closed"
    packet["collection"]["roster_open"] = False
    packet["eligibility"]["roster_status"] = "fixed"
    assert any("published tally" in error for error in structure_errors(packet))

    empty = _packet()
    empty["status"] = "open"
    empty["collection"] = {"roster_open": False, "ballots_open": True}
    errors = structure_errors(empty)
    assert any("seats filled" in error for error in errors)
    assert any("roster_status=fixed" in error for error in errors)


def test_community_tally_signoff_and_decision():
    packet = _fill(deepcopy(load()))
    open_packet(packet, opened="2026-12-22")
    assert packet["signoff"]["maintainer"] is None
    assert packet["signoff"]["release_maintainer"] is None
    for role in ROLE_IDS:
        add_ballot(
            packet,
            f"{role}-voter",
            PROMOTE,
            0.8,
            f"{role} accepts the tradeoff after reading the evidence.",
            coi_detail="none",
        )
    tally = tally_packet(packet)
    assert tally["result"] == "promote"
    with pytest.raises(CollectionError, match="sign-off"):
        record_community_decision(packet, "dhaupin", "Signed community tally.")
    record_signoff(
        packet,
        "maintainer",
        "dhaupin",
        "Reviewed the tally and votes.",
        signed_at="2026-12-23",
    )
    assert packet["signoff"]["state"] == "maintainer-recorded"
    with pytest.raises(CollectionError, match="sign-off"):
        record_community_decision(packet, "dhaupin", "Signed community tally.")
    record_signoff(
        packet,
        "release-maintainer",
        "release-one",
        "Reviewed the tally and migration note.",
        signed_at="2026-12-23",
    )
    assert packet["signoff"]["state"] == "complete"
    assert packet["signoff"]["state"] == "complete"
    assert signoff_ready(packet) is True
    assert real_votes_ready(packet) is True
    assert maintainer_decision_ready(packet) is False
    assert structure_errors(packet) == []

    decision = record_community_decision(
        packet,
        "dhaupin",
        "Both sign-offs recorded; promote 7+5 in the next release.",
        decided_at="2026-12-23",
    )
    assert decision["authority"] == "community"
    assert decision["community_vote"] is True
    assert decision["quorum_met"] is True
    assert decision["result"] == "promote"
    assert packet["status"] == "decided"
    assert packet["binding"] is True
    assert packet["default_changed"] is False
    assert real_votes_ready(packet) is True
    assert structure_errors(packet) == []
    assert vote_errors(packet) == []
    report = status(packet)
    assert report["decision"]["authority"] == "community"
    assert report["signoff"]["state"] == "complete"


def test_signoff_and_community_decision_require_a_clean_tally():
    packet = _fill(_packet())
    open_packet(packet)
    with pytest.raises(CollectionError, match="tally is published"):
        record_signoff(packet, "maintainer", "dhaupin", "Not yet tallied.")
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
    with pytest.raises(CollectionError, match="keep or promote"):
        record_signoff(packet, "maintainer", "dhaupin", "Reviewed the blocked tally.")
    packet["signoff"]["maintainer"] = {
        "name": "dhaupin",
        "role": "maintainer",
        "signed_at": "2026-12-23",
        "basis": "recorded for the refusal test",
    }
    packet["signoff"]["release_maintainer"] = {
        "name": "release-one",
        "role": "release-maintainer",
        "signed_at": "2026-12-23",
        "basis": "recorded for the refusal test",
    }
    with pytest.raises(CollectionError, match="blocked or no-quorum"):
        record_community_decision(packet, "dhaupin", "A blocked tally cannot decide.")
