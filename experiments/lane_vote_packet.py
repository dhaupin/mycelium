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


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_recused(record: dict) -> bool:
    coi = _declared_coi(record)
    return coi is not None and coi.get("recusal") is True


def _roster_by_id(packet: dict) -> dict[str, dict]:
    return {
        entry["voter_id"]: entry
        for entry in _roster(packet)
        if isinstance(entry, dict) and isinstance(entry.get("voter_id"), str)
    }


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

    roster_status = None
    full_roster = False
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
        if (
            not isinstance(seats_per_role, int)
            or isinstance(seats_per_role, bool)
            or seats_per_role < 1
        ):
            errors.append("eligibility.seats_per_role must be a positive integer")
            seats_per_role = 1
        roster_status = eligibility.get("roster_status")
        if roster_status not in ("collecting", "filled", "fixed"):
            errors.append("eligibility.roster_status must be collecting, filled, or fixed")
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
            coi = _declared_coi(entry)
            if coi is None:
                errors.append(f"{where}.coi.declared must be true")
            elif not isinstance(coi.get("recusal"), bool):
                errors.append(f"{where}.coi.recusal must be a boolean")
        for role, count in role_seats.items():
            if count > seats_per_role:
                errors.append(f"role {role!r} has {count} seats, max {seats_per_role}")
        full_roster = all(
            role_seats.get(role, 0) >= seats_per_role for role in ROLE_IDS
        )
        if roster_status in ("filled", "fixed") and not full_roster:
            errors.append(
                f"eligibility.roster_status={roster_status} requires every seat filled"
            )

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
        state = tally.get("state")
        if state not in TALLY_STATES:
            errors.append(f"tally.state must be one of {TALLY_STATES}")
        counts = tally.get("counts")
        counts_ok = (
            isinstance(counts, dict)
            and set(counts) == {"keep", "promote", "abstain"}
            and all(_is_count(value) for value in counts.values())
        )
        if not isinstance(counts, dict) or set(counts) != {
            "keep",
            "promote",
            "abstain",
        }:
            errors.append("tally.counts must have keep/promote/abstain")
        elif not counts_ok:
            errors.append("tally.counts values must be non-negative integers")
        by_role = tally.get("by_role")
        by_role_ok = isinstance(by_role, dict) and set(by_role) == set(ROLE_IDS)
        if not isinstance(by_role, dict):
            errors.append("tally.by_role must be an object")
        elif set(by_role) != set(ROLE_IDS):
            errors.append(f"tally.by_role must have exactly {ROLE_IDS}")
        else:
            for role in ROLE_IDS:
                row = by_role.get(role)
                if (
                    not isinstance(row, dict)
                    or set(row) != {"keep", "promote", "abstain"}
                    or not all(_is_count(value) for value in row.values())
                ):
                    by_role_ok = False
                    errors.append(
                        f"tally.by_role.{role} must have non-negative keep/promote/abstain counts"
                    )
        if state == "published":
            expected = tally_from_votes(packet)
            if counts_ok and counts != expected["counts"]:
                errors.append("tally.counts must match the recorded votes")
            if by_role_ok and by_role != expected["by_role"]:
                errors.append("tally.by_role must match the recorded votes")
            if tally.get("quorum_met") is not expected["quorum_met"]:
                errors.append("tally.quorum_met must match the recorded votes")
            if tally.get("result") != expected["result"]:
                errors.append("tally.result must match the recorded votes")
        elif state == "not-tallied":
            if counts_ok and any(value != 0 for value in counts.values()):
                errors.append(
                    "tally.counts must be zero when the tally is not published"
                )
            if by_role_ok and any(
                value != 0 for row in by_role.values() for value in row.values()
            ):
                errors.append(
                    "tally.by_role must be zero when the tally is not published"
                )
            if tally.get("quorum_met") is not False:
                errors.append(
                    "tally.quorum_met must be false when the tally is not published"
                )
            if tally.get("result") is not None:
                errors.append("tally.result must be null when the tally is not published")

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
    else:
        for field, role in (
            ("maintainer", "maintainer"),
            ("release_maintainer", "release-maintainer"),
        ):
            entry = signoff.get(field)
            if entry is None:
                continue
            if not isinstance(entry, dict):
                errors.append(f"signoff.{field} must be an object or null")
                continue
            if entry.get("role") != role:
                errors.append(f"signoff.{field}.role must be {role}")
            for key in ("name", "signed_at", "basis"):
                if not isinstance(entry.get(key), str) or not entry[key].strip():
                    errors.append(f"signoff.{field}.{key} must be recorded")

    decision = packet.get("decision")
    if decision is not None:
        if not isinstance(decision, dict):
            errors.append("decision must be an object")
        else:
            authority = decision.get("authority")
            if authority not in ("maintainer", "community"):
                errors.append("decision.authority must be maintainer or community")
            elif authority == "maintainer":
                if decision.get("result") not in OPTION_IDS[:2]:
                    errors.append("decision.result must be a keep or promote option")
                if decision.get("community_vote") is not False:
                    errors.append("decision.community_vote must be false")
                if decision.get("quorum_met") is not False:
                    errors.append("decision.quorum_met must be false")
                if packet.get("status") == "decided" and _votes(packet):
                    errors.append(
                        "a maintainer decision must not override recorded ballots"
                    )
            else:
                if decision.get("result") not in ("keep", "promote"):
                    errors.append("a community decision result must be keep or promote")
                if decision.get("community_vote") is not True:
                    errors.append("a community decision requires community_vote=true")
                if decision.get("quorum_met") is not True:
                    errors.append("a community decision requires quorum_met=true")
                if packet.get("status") != "decided":
                    errors.append("a community decision requires status=decided")
                if not (
                    isinstance(tally, dict)
                    and tally.get("state") == "published"
                    and tally.get("result") == decision.get("result")
                    and tally.get("quorum_met") is True
                ):
                    errors.append(
                        "a community decision requires a published keep/promote tally with quorum met"
                    )
                if not signoff_ready(packet):
                    errors.append(
                        "a community decision requires maintainer and release-maintainer sign-off"
                    )
            for key in ("decided_by", "decided_at", "basis"):
                if not isinstance(decision.get(key), str) or not decision[key].strip():
                    errors.append(f"decision.{key} must be recorded")

    votes = packet.get("votes")
    if not isinstance(votes, list):
        errors.append("votes must be a list")
    elif packet.get("vote_count") != len(votes):
        errors.append("vote_count must match len(votes)")

    collection = packet.get("collection")
    if not isinstance(collection, dict):
        errors.append("collection must be an object")
    else:
        status = packet.get("status")
        roster_open = collection.get("roster_open")
        ballots_open = collection.get("ballots_open")
        for key in ("roster_open", "ballots_open"):
            if not isinstance(collection.get(key), bool):
                errors.append(f"collection.{key} must be a boolean")
        if status == "awaiting-votes" and ballots_open is True:
            errors.append("awaiting-votes must keep ballots closed")
        if status == "open" and ballots_open is not True:
            errors.append("open status requires collection.ballots_open=true")
        if status in ("closed", "decided", "cancelled") and ballots_open is True:
            errors.append(f"{status} must keep ballots closed")
        if ballots_open is True and roster_open is True:
            errors.append("ballots cannot be open while roster collection is open")
        if status in ("open", "closed") and roster_open is True:
            errors.append(f"{status} must keep collection.roster_open=false")
        if status in ("open", "closed") and not full_roster:
            errors.append(f"{status} requires all {len(ROLE_IDS)} seats filled")
        if status in ("open", "closed") and roster_status != "fixed":
            errors.append(f"{status} requires eligibility.roster_status=fixed")
        if status == "open" and isinstance(tally, dict) and tally.get("state") != "not-tallied":
            errors.append("open status must not publish a tally")
        if status == "closed":
            if not isinstance(tally, dict) or tally.get("state") != "published":
                errors.append("closed status requires a published tally")
            if binding is True:
                errors.append("closed status must keep binding=false")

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
    roster = _roster_by_id(packet)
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
        entry = None
        if not isinstance(voter, str) or not voter.strip():
            errors.append(f"{where}.voter_id must be a public handle")
        elif voter in seen:
            errors.append(f"{where}.voter_id is a duplicate")
        else:
            seen.add(voter)
            entry = roster.get(voter)
            if entry is None:
                errors.append(f"{where}.voter_id is not on the roster")

        if vote.get("role") not in ROLE_IDS:
            errors.append(f"{where}.role is not a voting role")
        elif entry is not None and vote.get("role") != entry.get("role"):
            errors.append(f"{where}.role does not match the roster seat")
        if vote.get("choice") not in OPTION_IDS:
            errors.append(f"{where}.choice is not a ballot option")
        if not _is_number(vote.get("confidence")) or not 0.0 <= vote["confidence"] <= 1.0:
            errors.append(f"{where}.confidence must be between 0 and 1")
        if not isinstance(vote.get("reason"), str) or not vote["reason"].strip():
            errors.append(f"{where}.reason must answer the role question")

        coi = _declared_coi(vote)
        if coi is None:
            errors.append(f"{where}.coi.declared must be true")
        else:
            recused = coi.get("recusal") is True
            if recused and vote.get("choice") != "abstain":
                errors.append(f"{where} recusal must be an abstain")
            if entry is not None and _is_recused(entry) and not recused:
                errors.append(
                    f"{where} voter is recorded as recused on the roster; "
                    "the ballot must declare recusal and use abstain"
                )

        if vote.get("blocking_objection") is True:
            objection = vote.get("objection")
            if not isinstance(objection, str) or not objection.strip():
                errors.append(f"{where} blocking objection needs objection text")
    return errors


def quorum_met(packet: dict) -> bool:
    roster = _roster(packet)
    if not roster:
        return False
    roster_by_id = _roster_by_id(packet)
    votes = _votes(packet)
    recused = {
        voter_id for voter_id, entry in roster_by_id.items() if _is_recused(entry)
    } | {
        vote.get("voter_id")
        for vote in votes
        if isinstance(vote, dict) and _is_recused(vote)
    }
    denominator = [
        entry
        for entry in roster
        if isinstance(entry, dict) and entry.get("voter_id") not in recused
    ]
    if not denominator:
        return False
    non_abstaining: list[dict] = []
    for vote in votes:
        if not isinstance(vote, dict):
            continue
        voter = vote.get("voter_id")
        entry = roster_by_id.get(voter)
        if entry is None or voter in recused:
            continue
        if vote.get("role") != entry.get("role"):
            continue
        if vote.get("choice") not in OPTION_IDS[:2]:
            continue
        if _declared_coi(vote) is None:
            continue
        non_abstaining.append(entry)
    needed = math.ceil(0.75 * len(denominator))
    if len(non_abstaining) < needed:
        return False
    roles = {entry.get("role") for entry in non_abstaining}
    return all(role in roles for role in ROLE_IDS)


def tally_from_votes(packet: dict) -> dict:
    """Compute counts, quorum, and result from the recorded ballots."""
    ballot = packet.get("ballot") if isinstance(packet.get("ballot"), dict) else {}
    labels = {
        option.get("id"): option.get("label")
        for option in ballot.get("options", [])
        if isinstance(option, dict)
    }
    counts = {"keep": 0, "promote": 0, "abstain": 0}
    by_role = {role: {"keep": 0, "promote": 0, "abstain": 0} for role in ROLE_IDS}
    for vote in _votes(packet):
        if not isinstance(vote, dict):
            continue
        label = labels.get(vote.get("choice"))
        if label not in counts:
            continue
        counts[label] += 1
        role = vote.get("role")
        if role in by_role:
            by_role[role][label] += 1
    met = quorum_met(packet)
    blocked = any(
        vote.get("blocking_objection") is True
        for vote in _votes(packet)
        if isinstance(vote, dict)
    )
    if not met:
        result = "no-quorum"
    elif blocked:
        result = "blocked"
    elif counts["promote"] > counts["keep"]:
        result = "promote"
    else:
        result = "keep"
    return {
        "counts": counts,
        "by_role": by_role,
        "quorum_met": met,
        "result": result,
    }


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
        and tally.get("result") in ("keep", "promote")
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
    if _votes(packet):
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
