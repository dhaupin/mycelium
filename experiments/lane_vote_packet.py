"""T52: validate the lane vote packet without casting or inventing votes.

Run: python -m experiments.lane_vote_packet --validate
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
PACKET = ROOT / "labs/data/lane_vote_packet.json"
SCHEMA = "mycelium-lane-vote-packet@1"
ROLE_IDS = ("hobbyist", "edge-maintainer", "release-maintainer", "accuracy-reviewer")
OPTION_IDS = (
    "keep-e8.v1.d64.b8.q6.r5",
    "promote-e8.v1.d64.b8.q7.r5",
    "abstain",
)
STATUSES = ("awaiting-votes", "open", "closed", "decided", "cancelled")
TALLY_STATES = ("not-tallied", "published")
REQUIRED_VOTE_FIELDS = ("voter_id", "role", "choice", "confidence", "reason", "coi")


def load(path: Path = PACKET) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _lane_ok(lane_id: object) -> bool:
    try:
        return LaneSpec.from_lane_id(lane_id).lane_id() == lane_id
    except (AttributeError, TypeError, ValueError):
        return False


def _is_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _declared_coi(vote: dict) -> dict | None:
    coi = vote.get("coi")
    if not isinstance(coi, dict) or coi.get("declared") is not True:
        return None
    return coi


def _roster(packet: dict) -> list:
    eligibility = packet.get("eligibility")
    if not isinstance(eligibility, dict):
        return []
    roster = eligibility.get("roster")
    return roster if isinstance(roster, list) else []


def _votes(packet: dict) -> list:
    votes = packet.get("votes")
    return votes if isinstance(votes, list) else []


def structure_errors(packet: dict, root: Path = ROOT) -> list[str]:
    errors: list[str] = []
    if not isinstance(packet, dict):
        return ["packet must be an object"]

    if packet.get("schema") != SCHEMA:
        errors.append(f"schema must be {SCHEMA}")
    if packet.get("status") not in STATUSES:
        errors.append(f"status must be one of {STATUSES}")
    binding = packet.get("binding")
    if binding is True:
        if packet.get("status") != "decided":
            errors.append("binding=true requires decided status")
        elif not (
            (real_votes_ready(packet) and signoff_ready(packet))
            or maintainer_decision_ready(packet)
        ):
            errors.append(
                "binding=true requires a community tally with both sign-offs "
                "or a maintainer decision with maintainer sign-off"
            )
    elif binding is not False:
        errors.append("binding must be a boolean")
    default_changed = packet.get("default_changed")
    if default_changed is True:
        if binding is not True:
            errors.append("default_changed=true requires binding=true")
    elif default_changed is not False:
        errors.append("default_changed must be a boolean")

    proposal = packet.get("proposal")
    if not isinstance(proposal, dict):
        errors.append("proposal must be an object")
    else:
        for key in ("from", "to"):
            if not _lane_ok(proposal.get(key)):
                errors.append(f"proposal.{key} is not a valid lane id")
        if proposal.get("from") == proposal.get("to"):
            errors.append("proposal.from and proposal.to must differ")

    roles = packet.get("roles")
    role_ids = []
    if not isinstance(roles, list):
        errors.append("roles must be a list")
    else:
        for role in roles:
            if not isinstance(role, dict):
                errors.append("each role must be an object")
                continue
            role_ids.append(role.get("id"))
            for key in ("id", "mandate", "question"):
                if not isinstance(role.get(key), str) or not role[key].strip():
                    errors.append(f"role {role.get('id')!r} is missing {key}")
            if not isinstance(role.get("seats"), int) or role["seats"] < 1:
                errors.append(f"role {role.get('id')!r} needs at least one seat")
        if tuple(role_ids) != ROLE_IDS:
            errors.append(f"roles must be exactly {ROLE_IDS}")

    ballot = packet.get("ballot")
    if not isinstance(ballot, dict):
        errors.append("ballot must be an object")
    else:
        option_ids = tuple(
            option.get("id")
            for option in ballot.get("options", [])
            if isinstance(option, dict)
        )
        if option_ids != OPTION_IDS:
            errors.append(f"ballot options must be {OPTION_IDS}")
        if tuple(ballot.get("required_fields", ())) != REQUIRED_VOTE_FIELDS:
            errors.append("ballot.required_fields does not match the vote contract")
        if not isinstance(ballot.get("vote_template"), dict):
            errors.append("ballot.vote_template must be an object")

    coi = packet.get("conflict_of_interest")
    if not isinstance(coi, dict) or coi.get("required") is not True:
        errors.append("conflict_of_interest.required must be true")
    elif not coi.get("rules") or not coi.get("material_interests"):
        errors.append("conflict_of_interest needs rules and material_interests")

    eligibility = packet.get("eligibility")
    if not isinstance(eligibility, dict):
        errors.append("eligibility must be an object")
    else:
        roster = eligibility.get("roster")
        if not isinstance(roster, list):
            errors.append("eligibility.roster must be a list")
            roster = []
        if eligibility.get("synthetic_voters") is not False:
            errors.append("eligibility.synthetic_voters must be false")
        seats_per_role = eligibility.get("seats_per_role", 1)
        seen_voters: set[str] = set()
        role_seats: dict[str, int] = {}
        for index, entry in enumerate(roster):
            where = f"eligibility.roster[{index}]"
            if not isinstance(entry, dict):
                errors.append(f"{where} must be an object")
                continue
            voter = entry.get("voter_id")
            if not isinstance(voter, str) or not voter.strip():
                errors.append(f"{where}.voter_id must be a public handle")
            elif voter in seen_voters:
                errors.append(f"{where}.voter_id is a duplicate")
            else:
                seen_voters.add(voter)
            role = entry.get("role")
            if role not in ROLE_IDS:
                errors.append(f"{where}.role is not a voting role")
            else:
                role_seats[role] = role_seats.get(role, 0) + 1
            if _declared_coi(entry) is None:
                errors.append(f"{where}.coi.declared must be true")
        for role, count in role_seats.items():
            if count > seats_per_role:
                errors.append(f"role {role!r} has {count} seats, max {seats_per_role}")

    quorum = packet.get("quorum")
    if not isinstance(quorum, dict):
        errors.append("quorum must be an object")
    else:
        if quorum.get("min_fraction_of_roster") != 0.75:
            errors.append("quorum.min_fraction_of_roster must be 0.75")
        if quorum.get("min_non_abstaining_per_role") != 1:
            errors.append("quorum.min_non_abstaining_per_role must be 1")
        if quorum.get("rounding") != "ceil":
            errors.append("quorum.rounding must be ceil")

    tally = packet.get("tally")
    if not isinstance(tally, dict):
        errors.append("tally must be an object")
    else:
        if tally.get("state") not in TALLY_STATES:
            errors.append(f"tally.state must be one of {TALLY_STATES}")
        counts = tally.get("counts")
        if not isinstance(counts, dict) or set(counts) != {
            "keep",
            "promote",
            "abstain",
        }:
            errors.append("tally.counts must have keep/promote/abstain")
        if not isinstance(tally.get("by_role"), dict):
            errors.append("tally.by_role must be an object")
        elif set(tally["by_role"]) != set(ROLE_IDS):
            errors.append(f"tally.by_role must have exactly {ROLE_IDS}")

    authority = packet.get("authority")
    if not isinstance(authority, dict):
        errors.append("authority must be an object")
    else:
        if not authority.get("binding_requires"):
            errors.append("authority.binding_requires must not be empty")
        if not authority.get("cannot"):
            errors.append("authority.cannot must not be empty")

    signoff = packet.get("signoff")
    if not isinstance(signoff, dict) or signoff.get("required") is not True:
        errors.append("signoff.required must be true")

    decision = packet.get("decision")
    if decision is not None:
        if not isinstance(decision, dict):
            errors.append("decision must be an object")
        else:
            if decision.get("authority") != "maintainer":
                errors.append("decision.authority must be maintainer")
            if decision.get("result") not in OPTION_IDS[:2]:
                errors.append("decision.result must be a keep or promote option")
            for key in ("decided_by", "decided_at", "basis"):
                if not isinstance(decision.get(key), str) or not decision[key].strip():
                    errors.append(f"decision.{key} must be recorded")
            if decision.get("community_vote") is not False:
                errors.append("decision.community_vote must be false")
            if decision.get("quorum_met") is not False:
                errors.append("decision.quorum_met must be false")

    votes = packet.get("votes")
    if not isinstance(votes, list):
        errors.append("votes must be a list")
    elif packet.get("vote_count") != len(votes):
        errors.append("vote_count must match len(votes)")

    collection = packet.get("collection")
    if not isinstance(collection, dict):
        errors.append("collection must be an object")
    else:
        for key in ("roster_open", "ballots_open"):
            if not isinstance(collection.get(key), bool):
                errors.append(f"collection.{key} must be a boolean")
        if packet.get("status") == "awaiting-votes" and collection.get("ballots_open") is True:
            errors.append("awaiting-votes must keep ballots closed")
        if packet.get("status") == "open" and collection.get("ballots_open") is not True:
            errors.append("open status requires collection.ballots_open=true")
        if packet.get("status") in ("closed", "decided", "cancelled") and collection.get(
            "ballots_open"
        ) is True:
            errors.append(f"{packet.get('status')} must keep ballots closed")

    if packet.get("status") == "decided" and not (
        real_votes_ready(packet) or maintainer_decision_ready(packet)
    ):
        errors.append("decided status requires a community tally or maintainer decision")

    if packet.get("status") == "awaiting-votes":
        if votes:
            errors.append("awaiting-votes must not contain ballots")
        if isinstance(tally, dict) and tally.get("state") != "not-tallied":
            errors.append("awaiting-votes must not publish a tally")

    evidence = packet.get("evidence")
    if not isinstance(evidence, dict) or not evidence:
        errors.append("evidence must be a non-empty object")
    else:
        for name, rel in evidence.items():
            if not isinstance(rel, str) or not (root / rel).exists():
                errors.append(f"evidence {name} does not resolve: {rel!r}")

    for key in ("packet_id", "created", "notes", "next_actions", "reproduce"):
        if key not in packet:
            errors.append(f"missing {key}")
    return errors


def vote_errors(packet: dict) -> list[str]:
    errors: list[str] = []
    roster = _roster(packet)
    roster_ids = {
        entry.get("voter_id") for entry in roster if isinstance(entry, dict)
    }
    seen: set[str] = set()
    for index, vote in enumerate(_votes(packet)):
        where = f"votes[{index}]"
        if not isinstance(vote, dict):
            errors.append(f"{where} must be an object")
            continue
        for field in REQUIRED_VOTE_FIELDS:
            if field not in vote:
                errors.append(f"{where} is missing {field}")

        voter = vote.get("voter_id")
        if not isinstance(voter, str) or not voter.strip():
            errors.append(f"{where}.voter_id must be a public handle")
        elif voter in seen:
            errors.append(f"{where}.voter_id is a duplicate")
        else:
            seen.add(voter)
            if voter not in roster_ids:
                errors.append(f"{where}.voter_id is not on the roster")

        if vote.get("role") not in ROLE_IDS:
            errors.append(f"{where}.role is not a voting role")
        if vote.get("choice") not in OPTION_IDS:
            errors.append(f"{where}.choice is not a ballot option")
        if not _is_number(vote.get("confidence")) or not 0.0 <= vote["confidence"] <= 1.0:
            errors.append(f"{where}.confidence must be between 0 and 1")
        if not isinstance(vote.get("reason"), str) or not vote["reason"].strip():
            errors.append(f"{where}.reason must answer the role question")

        coi = _declared_coi(vote)
        if coi is None:
            errors.append(f"{where}.coi.declared must be true")
        elif coi.get("recusal") is True and vote.get("choice") != "abstain":
            errors.append(f"{where} recusal must be an abstain")

        if vote.get("blocking_objection") is True:
            objection = vote.get("objection")
            if not isinstance(objection, str) or not objection.strip():
                errors.append(f"{where} blocking objection needs objection text")
    return errors


def quorum_met(packet: dict) -> bool:
    roster = _roster(packet)
    if not roster:
        return False
    votes = _votes(packet)
    recused = {
        vote.get("voter_id")
        for vote in votes
        if isinstance(vote, dict)
        and _declared_coi(vote) is not None
        and vote["coi"].get("recusal") is True
    }
    denominator = [
        entry
        for entry in roster
        if isinstance(entry, dict) and entry.get("voter_id") not in recused
    ]
    if not denominator:
        return False
    non_abstaining = [
        vote
        for vote in votes
        if isinstance(vote, dict)
        and vote.get("choice") in OPTION_IDS[:2]
        and _declared_coi(vote) is not None
        and vote["coi"].get("recusal") is not True
    ]
    needed = math.ceil(0.75 * len(denominator))
    if len(non_abstaining) < needed:
        return False
    roles = {vote.get("role") for vote in non_abstaining}
    return all(role in roles for role in ROLE_IDS)


def real_votes_ready(packet: dict) -> bool:
    if packet.get("status") not in ("closed", "decided"):
        return False
    if not _votes(packet) or vote_errors(packet):
        return False
    tally = packet.get("tally")
    if not isinstance(tally, dict):
        return False
    return (
        tally.get("state") == "published"
        and tally.get("quorum_met") is True
        and quorum_met(packet)
    )


def maintainer_signoff_ready(packet: dict) -> bool:
    signoff = packet.get("signoff")
    if not isinstance(signoff, dict):
        return False
    entry = signoff.get("maintainer")
    return (
        isinstance(entry, dict)
        and bool(entry.get("name"))
        and bool(entry.get("signed_at"))
    )


def maintainer_decision_ready(packet: dict) -> bool:
    if packet.get("status") != "decided":
        return False
    decision = packet.get("decision")
    if not isinstance(decision, dict):
        return False
    if decision.get("authority") != "maintainer":
        return False
    if decision.get("result") not in OPTION_IDS[:2]:
        return False
    if decision.get("community_vote") is not False:
        return False
    if decision.get("quorum_met") is not False:
        return False
    if not all(
        isinstance(decision.get(key), str) and decision[key].strip()
        for key in ("decided_by", "decided_at", "basis")
    ):
        return False
    return maintainer_signoff_ready(packet)


def signoff_ready(packet: dict) -> bool:
    signoff = packet.get("signoff")
    if not isinstance(signoff, dict):
        return False
    return all(
        isinstance(signoff.get(role), dict)
        and bool(signoff[role].get("name"))
        and bool(signoff[role].get("signed_at"))
        for role in ("maintainer", "release_maintainer")
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, default=PACKET)
    parser.add_argument(
        "--validate",
        action="store_true",
        help="validate the packet; validation is also the default",
    )
    args = parser.parse_args()
    packet = load(args.packet)
    errors = structure_errors(packet) + vote_errors(packet)
    summary = {
        "packet": str(args.packet),
        "schema": packet.get("schema"),
        "status": packet.get("status"),
        "roles": [role.get("id") for role in packet.get("roles", [])],
        "roster": len(_roster(packet)),
        "votes": len(_votes(packet)),
        "quorum_met": quorum_met(packet),
        "real_votes_ready": real_votes_ready(packet),
        "maintainer_decision_ready": maintainer_decision_ready(packet),
        "signoff_ready": signoff_ready(packet),
        "binding": packet.get("binding"),
        "default_changed": packet.get("default_changed"),
        "errors": errors,
    }
    print(json.dumps(summary, indent=2))
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
