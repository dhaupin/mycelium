"""T52: collect real roster entries and ballots for the lane vote packet.

The tool writes only what a caller provides. It never generates voters or
votes, and it refuses a ballot before the roster is fixed. Every write is
validated on a copy first, so a refused call leaves the packet unchanged.
A write updates the packet only; run `python -m experiments.community_store`
after a recorded change to rebuild the public /community snapshot.

Run:
    python -m experiments.lane_vote_collect status
    python -m experiments.lane_vote_collect roster-add --voter-id HANDLE --role ROLE --coi-detail TEXT
    python -m experiments.lane_vote_collect open
    python -m experiments.lane_vote_collect ballot-add --voter-id HANDLE --choice CHOICE --confidence 0.8 --reason TEXT --coi-detail TEXT
    python -m experiments.lane_vote_collect tally
    python -m experiments.lane_vote_collect signoff --role maintainer --name HANDLE --basis TEXT
    python -m experiments.lane_vote_collect community-decide --decided-by HANDLE --basis TEXT
    python -m experiments.lane_vote_collect maintainer-decide --decided-by HANDLE --result CHOICE --basis TEXT
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import tempfile
from copy import deepcopy
from datetime import date
from pathlib import Path

from experiments.lane_vote_packet import (
    OPTION_IDS,
    PACKET,
    ROLE_IDS,
    load,
    quorum_met,
    signoff_ready,
    structure_errors,
    tally_from_votes,
    vote_errors,
)

HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")
SIGNOFF_ROLES = {"maintainer": "maintainer", "release-maintainer": "release_maintainer"}


class CollectionError(ValueError):
    """A roster or ballot write would break the packet contract."""


def _save(path: Path, packet: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(packet, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as handle:
        handle.write(payload)
        temporary = Path(handle.name)
    os.replace(temporary, path)


def _handle(value: str) -> str:
    handle = value.strip().lstrip("@")
    if not HANDLE_RE.fullmatch(handle):
        raise CollectionError("voter_id must be a GitHub-style public handle")
    return handle


def _roster(packet: dict) -> list:
    eligibility = packet.get("eligibility")
    if not isinstance(eligibility, dict):
        raise CollectionError("packet eligibility is missing")
    roster = eligibility.setdefault("roster", [])
    if not isinstance(roster, list):
        raise CollectionError("packet eligibility.roster must be a list")
    return roster


def _coi(detail: str, relationships: list[str] | None, recusal: bool) -> dict:
    text = detail.strip()
    if not text:
        raise CollectionError("a conflict-of-interest detail is required")
    return {
        "declared": True,
        "relationships": [item for item in (relationships or []) if item],
        "recusal": bool(recusal),
        "detail": text,
    }


def _commit(packet: dict, candidate: dict) -> None:
    packet.clear()
    packet.update(candidate)


def _full_roster(packet: dict, roster: list) -> bool:
    seats = int(packet.get("eligibility", {}).get("seats_per_role", 1))
    return all(
        sum(1 for item in roster if isinstance(item, dict) and item.get("role") == role_id)
        >= seats
        for role_id in ROLE_IDS
    )


def _signoff_state(signoff: dict) -> str:
    maintainer = isinstance(signoff.get("maintainer"), dict)
    release = isinstance(signoff.get("release_maintainer"), dict)
    if maintainer and release:
        return "complete"
    if maintainer:
        return "maintainer-recorded"
    if release:
        return "release-recorded"
    return "missing"


def add_roster(
    packet: dict,
    voter_id: str,
    role: str,
    *,
    coi_detail: str,
    relationships: list[str] | None = None,
    recusal: bool = False,
) -> dict:
    """Add one real person to the roster before the ballot opens."""
    candidate = deepcopy(packet)
    collection = candidate.get("collection")
    if not isinstance(collection, dict):
        collection = {}
        candidate["collection"] = collection
    collecting = candidate.get("status") == "awaiting-votes" or (
        candidate.get("status") == "decided" and collection.get("roster_open") is True
    )
    if not collecting or collection.get("ballots_open") is True:
        raise CollectionError("the roster is fixed once the packet is open")
    handle = _handle(voter_id)
    if role not in ROLE_IDS:
        raise CollectionError(f"role must be one of {ROLE_IDS}")
    roster = _roster(candidate)
    if any(entry.get("voter_id") == handle for entry in roster if isinstance(entry, dict)):
        raise CollectionError(f"{handle} is already on the roster")
    seats = int(candidate.get("eligibility", {}).get("seats_per_role", 1))
    filled = sum(1 for entry in roster if isinstance(entry, dict) and entry.get("role") == role)
    if filled >= seats:
        raise CollectionError(f"role {role!r} already has {filled} seat(s)")
    entry = {
        "voter_id": handle,
        "role": role,
        "coi": _coi(coi_detail, relationships, recusal),
    }
    roster.append(entry)
    candidate["eligibility"]["roster_status"] = (
        "filled" if _full_roster(candidate, roster) else "collecting"
    )
    candidate["vote_count"] = len(candidate.get("votes", []))
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return entry


def open_packet(packet: dict, *, opened: str | None = None) -> dict:
    """Fix the roster and open the ballot once every seat is filled."""
    candidate = deepcopy(packet)
    collection = candidate.get("collection")
    if not isinstance(collection, dict):
        collection = {}
        candidate["collection"] = collection
    can_open = candidate.get("status") == "awaiting-votes" or (
        candidate.get("status") == "decided" and collection.get("roster_open") is True
    )
    if not can_open:
        raise CollectionError("only an awaiting-votes packet or an open roster collection can open")
    roster = _roster(candidate)
    seats = int(candidate.get("eligibility", {}).get("seats_per_role", 1))
    by_role = {role: 0 for role in ROLE_IDS}
    for entry in roster:
        if isinstance(entry, dict) and entry.get("role") in by_role:
            by_role[entry["role"]] += 1
    missing = [role for role in ROLE_IDS if by_role[role] < seats]
    if missing:
        raise CollectionError(f"cannot open; seats are empty: {', '.join(missing)}")
    if candidate.get("votes"):
        raise CollectionError("an awaiting-votes packet must not contain ballots")
    day = opened or date.today().isoformat()
    candidate["status"] = "open"
    candidate["binding"] = False
    candidate["default_changed"] = False
    candidate["eligibility"]["roster_status"] = "fixed"
    collection["roster_open"] = False
    collection["ballots_open"] = True
    collection["roster_fixed_at"] = day
    collection["ballots_opened"] = day
    collection["note"] = (
        "Roster fixed; ballots are open until the maintainer publishes the tally."
    )
    # A new ballot round starts with no community sign-off. The old maintainer
    # decision stays in `decision` as history, but its sign-off does not carry
    # into a community vote.
    signoff = candidate.get("signoff")
    if isinstance(signoff, dict):
        signoff["state"] = "missing"
        signoff["maintainer"] = None
        signoff["release_maintainer"] = None
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return packet


def add_ballot(
    packet: dict,
    voter_id: str,
    choice: str,
    confidence: float,
    reason: str,
    *,
    coi_detail: str,
    relationships: list[str] | None = None,
    recusal: bool = False,
    blocking_objection: bool = False,
    objection: str = "",
) -> dict:
    """Append one real ballot from a voter on the fixed roster."""
    candidate = deepcopy(packet)
    collection = candidate.get("collection") if isinstance(candidate.get("collection"), dict) else {}
    if candidate.get("status") != "open":
        raise CollectionError("ballots are accepted only while status=open")
    if collection.get("ballots_open") is not True:
        raise CollectionError("ballots are accepted only while collection.ballots_open=true")
    handle = _handle(voter_id)
    if choice not in OPTION_IDS:
        raise CollectionError(f"choice must be one of {OPTION_IDS}")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
        raise CollectionError("confidence must be a number from 0 to 1")
    if not math.isfinite(confidence) or not 0.0 <= confidence <= 1.0:
        raise CollectionError("confidence must be a number from 0 to 1")
    text = reason.strip()
    if not text:
        raise CollectionError("reason must answer the role question")
    roster = _roster(candidate)
    entry = next(
        (item for item in roster if isinstance(item, dict) and item.get("voter_id") == handle),
        None,
    )
    if entry is None:
        raise CollectionError(f"{handle} is not on the fixed roster")
    roster_recused = isinstance(entry.get("coi"), dict) and entry["coi"].get("recusal") is True
    if roster_recused and (not recusal or choice != "abstain"):
        raise CollectionError(
            "this roster seat is recorded as recused; use choice=abstain with recusal"
        )
    if recusal and choice != "abstain":
        raise CollectionError("a recusal must use choice=abstain")
    if blocking_objection and not objection.strip():
        raise CollectionError("a blocking objection needs objection text")
    votes = candidate.setdefault("votes", [])
    if any(item.get("voter_id") == handle for item in votes if isinstance(item, dict)):
        raise CollectionError(f"{handle} already cast a ballot")
    ballot = {
        "voter_id": handle,
        "role": entry.get("role"),
        "choice": choice,
        "confidence": float(confidence),
        "reason": text,
        "coi": _coi(coi_detail, relationships, recusal),
        "blocking_objection": bool(blocking_objection),
        "objection": objection.strip(),
    }
    votes.append(ballot)
    candidate["vote_count"] = len(votes)
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return ballot


def tally_packet(packet: dict) -> dict:
    """Close the ballot and publish a tally from the recorded votes."""
    candidate = deepcopy(packet)
    if candidate.get("status") not in ("open", "closed"):
        raise CollectionError("only an open packet can be tallied")
    errors = vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    computed = tally_from_votes(candidate)
    collection = candidate.setdefault("collection", {})
    collection["roster_open"] = False
    collection["ballots_open"] = False
    collection["closed_at"] = date.today().isoformat()
    collection["note"] = "Ballots are closed; the tally is published."
    candidate["status"] = "closed"
    candidate["binding"] = False
    candidate["tally"] = {
        **candidate.get("tally", {}),
        "state": "published",
        "counts": computed["counts"],
        "by_role": computed["by_role"],
        "quorum_met": computed["quorum_met"],
        "result": computed["result"],
    }
    candidate["vote_count"] = len(candidate.get("votes", []))
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return packet["tally"]


def record_maintainer_decision(
    packet: dict,
    decided_by: str,
    result: str,
    basis: str,
    *,
    signed_at: str | None = None,
) -> dict:
    """Record a single-maintainer decision when no ballot is under way."""
    candidate = deepcopy(packet)
    collection = candidate.get("collection") if isinstance(candidate.get("collection"), dict) else {}
    status = candidate.get("status")
    if candidate.get("votes"):
        raise CollectionError("a maintainer decision cannot override recorded ballots")
    if collection.get("ballots_open") is True or status == "open":
        raise CollectionError("a maintainer decision cannot override an open ballot")
    roster = _roster(candidate)
    if (
        candidate.get("eligibility", {}).get("roster_status") in ("filled", "fixed")
        or _full_roster(candidate, roster)
    ):
        raise CollectionError("a maintainer decision cannot override a full roster")
    if status not in ("awaiting-votes", "decided") or (
        status == "decided" and collection.get("roster_open") is not True
    ):
        raise CollectionError(
            "a maintainer decision needs an undecided packet or an open roster collection"
        )
    if result not in OPTION_IDS[:2]:
        raise CollectionError("result must be a keep or promote option")
    text = basis.strip()
    if not text:
        raise CollectionError("basis must record what was reviewed")
    handle = _handle(decided_by)
    signed = signed_at or date.today().isoformat()
    candidate["status"] = "decided"
    candidate["binding"] = True
    candidate["default_changed"] = False
    candidate["decision"] = {
        "authority": "maintainer",
        "decided_by": handle,
        "decided_at": signed,
        "result": result,
        "community_vote": False,
        "quorum_met": False,
        "basis": text,
        "reviewed_evidence": sorted((candidate.get("evidence") or {}).keys()),
    }
    signoff = candidate.setdefault("signoff", {})
    signoff["required"] = True
    signoff["maintainer"] = {
        "name": handle,
        "role": "maintainer",
        "signed_at": signed,
        "basis": text,
    }
    signoff["release_maintainer"] = None
    signoff["state"] = _signoff_state(signoff)
    signoff["note"] = (
        "A maintainer decision requires the maintainer sign-off only. "
        "A community vote requires both maintainer and release-maintainer sign-offs."
    )
    collection["roster_open"] = False
    collection["ballots_open"] = False
    collection["closed_at"] = signed
    if roster:
        collection["note"] = (
            f"Roster collection ended with {len(roster)} of 4 seats confirmed and no "
            "ballot opened; the maintainer decision path is active. Aliases and "
            "same-owner accounts were not used."
        )
    else:
        collection["note"] = (
            "No four-person real roster exists. Aliases and same-owner accounts "
            "were not used; the maintainer decision path is active."
        )
    candidate["vote_count"] = len(candidate.get("votes", []))
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return packet["decision"]


def record_signoff(
    packet: dict,
    role: str,
    name: str,
    basis: str,
    *,
    signed_at: str | None = None,
) -> dict:
    """Record a maintainer or release-maintainer sign-off on a community tally."""
    if role not in SIGNOFF_ROLES:
        raise CollectionError(f"role must be one of {tuple(SIGNOFF_ROLES)}")
    candidate = deepcopy(packet)
    if candidate.get("status") != "closed":
        raise CollectionError("sign-off is recorded only after the ballot closes and the tally is published")
    tally = candidate.get("tally") if isinstance(candidate.get("tally"), dict) else {}
    if tally.get("state") != "published":
        raise CollectionError("sign-off needs a published tally")
    if tally.get("result") not in ("keep", "promote") or tally.get("quorum_met") is not True:
        raise CollectionError("sign-off needs a keep or promote tally with quorum met")
    errors = vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    handle = _handle(name)
    text = basis.strip()
    if not text:
        raise CollectionError("basis must record what was reviewed")
    signed = signed_at or date.today().isoformat()
    signoff = candidate.setdefault("signoff", {})
    if not isinstance(signoff, dict):
        raise CollectionError("packet signoff must be an object")
    field = SIGNOFF_ROLES[role]
    signoff[field] = {
        "name": handle,
        "role": role,
        "signed_at": signed,
        "basis": text,
    }
    signoff["required"] = True
    signoff["state"] = _signoff_state(signoff)
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return packet["signoff"][field]


def record_community_decision(
    packet: dict,
    decided_by: str,
    basis: str,
    *,
    decided_at: str | None = None,
) -> dict:
    """Record a signed community tally as the packet decision. No default change."""
    candidate = deepcopy(packet)
    if candidate.get("status") != "closed":
        raise CollectionError("a community decision needs a closed packet with a published tally")
    tally = candidate.get("tally") if isinstance(candidate.get("tally"), dict) else {}
    if tally.get("state") != "published" or tally.get("quorum_met") is not True:
        raise CollectionError("a community decision needs a published tally with quorum met")
    if tally.get("result") not in ("keep", "promote"):
        raise CollectionError("a blocked or no-quorum tally cannot be recorded as a decision")
    errors = vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    if not signoff_ready(candidate):
        raise CollectionError(
            "a community decision needs maintainer and release-maintainer sign-off"
        )
    handle = _handle(decided_by)
    text = basis.strip()
    if not text:
        raise CollectionError("basis must record what was reviewed")
    day = decided_at or date.today().isoformat()
    candidate["status"] = "decided"
    candidate["binding"] = True
    candidate["default_changed"] = False
    candidate["decision"] = {
        "authority": "community",
        "decided_by": handle,
        "decided_at": day,
        "result": tally["result"],
        "community_vote": True,
        "quorum_met": True,
        "basis": text,
        "reviewed_evidence": sorted((candidate.get("evidence") or {}).keys()),
    }
    collection = candidate.setdefault("collection", {})
    collection["roster_open"] = False
    collection["ballots_open"] = False
    collection["note"] = (
        "Community tally signed off and recorded; the default changes only in a release."
    )
    candidate["vote_count"] = len(candidate.get("votes", []))
    errors = structure_errors(candidate) + vote_errors(candidate)
    if errors:
        raise CollectionError("; ".join(errors))
    _commit(packet, candidate)
    return packet["decision"]


def status(packet: dict) -> dict:
    roster = packet.get("eligibility", {}).get("roster", [])
    collection = packet.get("collection") if isinstance(packet.get("collection"), dict) else {}
    decision = packet.get("decision") if isinstance(packet.get("decision"), dict) else {}
    tally = packet.get("tally") if isinstance(packet.get("tally"), dict) else {}
    signoff = packet.get("signoff") if isinstance(packet.get("signoff"), dict) else {}
    return {
        "packet": packet.get("packet_id"),
        "status": packet.get("status"),
        "roster_status": packet.get("eligibility", {}).get("roster_status"),
        "roster_open": collection.get("roster_open"),
        "ballots_open": collection.get("ballots_open"),
        "roster": len(roster),
        "seats": {
            role: sum(
                1
                for entry in roster
                if isinstance(entry, dict) and entry.get("role") == role
            )
            for role in ROLE_IDS
        },
        "votes": len(packet.get("votes", [])),
        "tally": {
            "state": tally.get("state"),
            "quorum_met": tally.get("quorum_met"),
            "result": tally.get("result"),
        }
        if tally
        else None,
        "quorum_met": quorum_met(packet),
        "signoff": {
            "state": signoff.get("state"),
            "maintainer": isinstance(signoff.get("maintainer"), dict),
            "release_maintainer": isinstance(signoff.get("release_maintainer"), dict),
        },
        "decision": {
            "authority": decision.get("authority"),
            "result": decision.get("result"),
            "community_vote": decision.get("community_vote"),
        }
        if decision
        else None,
        "binding": packet.get("binding"),
        "default_changed": packet.get("default_changed"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--packet", type=Path, default=PACKET)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")

    roster = sub.add_parser("roster-add")
    roster.add_argument("--voter-id", required=True)
    roster.add_argument("--role", required=True, choices=ROLE_IDS)
    roster.add_argument("--coi-detail", required=True)
    roster.add_argument("--relationship", action="append", default=[])
    roster.add_argument("--recusal", action="store_true")

    sub.add_parser("open")

    ballot = sub.add_parser("ballot-add")
    ballot.add_argument("--voter-id", required=True)
    ballot.add_argument("--choice", required=True, choices=OPTION_IDS)
    ballot.add_argument("--confidence", type=float, required=True)
    ballot.add_argument("--reason", required=True)
    ballot.add_argument("--coi-detail", required=True)
    ballot.add_argument("--relationship", action="append", default=[])
    ballot.add_argument("--recusal", action="store_true")
    ballot.add_argument("--blocking-objection", action="store_true")
    ballot.add_argument("--objection", default="")

    sub.add_parser("tally")

    decide = sub.add_parser("maintainer-decide")
    decide.add_argument("--decided-by", required=True)
    decide.add_argument("--result", required=True, choices=OPTION_IDS[:2])
    decide.add_argument("--basis", required=True)
    decide.add_argument("--signed-at", default=None)

    signoff = sub.add_parser("signoff")
    signoff.add_argument("--role", required=True, choices=tuple(SIGNOFF_ROLES))
    signoff.add_argument("--name", required=True)
    signoff.add_argument("--basis", required=True)
    signoff.add_argument("--signed-at", default=None)

    community = sub.add_parser("community-decide")
    community.add_argument("--decided-by", required=True)
    community.add_argument("--basis", required=True)
    community.add_argument("--decided-at", default=None)

    args = parser.parse_args()
    try:
        packet = load(args.packet)
        if args.command == "status":
            print(json.dumps(status(packet), indent=2))
            return
        if args.command == "roster-add":
            add_roster(
                packet,
                args.voter_id,
                args.role,
                coi_detail=args.coi_detail,
                relationships=args.relationship,
                recusal=args.recusal,
            )
        elif args.command == "open":
            open_packet(packet)
        elif args.command == "ballot-add":
            add_ballot(
                packet,
                args.voter_id,
                args.choice,
                args.confidence,
                args.reason,
                coi_detail=args.coi_detail,
                relationships=args.relationship,
                recusal=args.recusal,
                blocking_objection=args.blocking_objection,
                objection=args.objection,
            )
        elif args.command == "tally":
            tally_packet(packet)
        elif args.command == "maintainer-decide":
            record_maintainer_decision(
                packet,
                args.decided_by,
                args.result,
                args.basis,
                signed_at=args.signed_at,
            )
        elif args.command == "signoff":
            record_signoff(
                packet,
                args.role,
                args.name,
                args.basis,
                signed_at=args.signed_at,
            )
        elif args.command == "community-decide":
            record_community_decision(
                packet,
                args.decided_by,
                args.basis,
                decided_at=args.decided_at,
            )
        _save(args.packet, packet)
        print(json.dumps(status(packet), indent=2))
    except CollectionError as error:
        raise SystemExit(f"error: {error}") from error


if __name__ == "__main__":
    main()
