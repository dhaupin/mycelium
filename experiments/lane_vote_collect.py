"""T52: collect real roster entries and ballots for the lane vote packet.

The tool writes only what a caller provides. It never generates voters or
votes, and it refuses a ballot before the roster is fixed.

Run:
    python -m experiments.lane_vote_collect status
    python -m experiments.lane_vote_collect roster-add --voter-id HANDLE --role ROLE --coi-detail TEXT
    python -m experiments.lane_vote_collect open
    python -m experiments.lane_vote_collect ballot-add --voter-id HANDLE --choice CHOICE --confidence 0.8 --reason TEXT --coi-detail TEXT
    python -m experiments.lane_vote_collect tally
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from experiments.lane_vote_packet import (
    OPTION_IDS,
    PACKET,
    ROLE_IDS,
    load,
    quorum_met,
    structure_errors,
    vote_errors,
)

HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")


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
    if packet.get("status") != "awaiting-votes":
        raise CollectionError("the roster is fixed once the packet is open")
    handle = _handle(voter_id)
    if role not in ROLE_IDS:
        raise CollectionError(f"role must be one of {ROLE_IDS}")
    roster = _roster(packet)
    if any(entry.get("voter_id") == handle for entry in roster if isinstance(entry, dict)):
        raise CollectionError(f"{handle} is already on the roster")
    seats = int(packet.get("eligibility", {}).get("seats_per_role", 1))
    filled = sum(1 for entry in roster if isinstance(entry, dict) and entry.get("role") == role)
    if filled >= seats:
        raise CollectionError(f"role {role!r} already has {filled} seat(s)")
    entry = {
        "voter_id": handle,
        "role": role,
        "coi": _coi(coi_detail, relationships, recusal),
    }
    roster.append(entry)
    packet["eligibility"]["roster_status"] = (
        "filled"
        if all(
            sum(1 for item in roster if isinstance(item, dict) and item.get("role") == role_id)
            >= seats
            for role_id in ROLE_IDS
        )
        else "collecting"
    )
    packet["vote_count"] = len(packet.get("votes", []))
    errors = structure_errors(packet)
    if errors:
        raise CollectionError("; ".join(errors))
    return entry


def open_packet(packet: dict, *, opened: str | None = None) -> dict:
    """Fix the roster and open the ballot once every seat is filled."""
    if packet.get("status") != "awaiting-votes":
        raise CollectionError("only an awaiting-votes packet can open")
    roster = _roster(packet)
    by_role = {role: 0 for role in ROLE_IDS}
    for entry in roster:
        if isinstance(entry, dict) and entry.get("role") in by_role:
            by_role[entry["role"]] += 1
    missing = [role for role in ROLE_IDS if by_role[role] < 1]
    if missing:
        raise CollectionError(f"cannot open; seats are empty: {', '.join(missing)}")
    if packet.get("votes"):
        raise CollectionError("an awaiting-votes packet must not contain ballots")
    packet["status"] = "open"
    packet["eligibility"]["roster_status"] = "fixed"
    collection = packet.setdefault("collection", {})
    collection["roster_open"] = False
    collection["ballots_open"] = True
    collection["roster_fixed_at"] = opened or date.today().isoformat()
    errors = structure_errors(packet) + vote_errors(packet)
    if errors:
        raise CollectionError("; ".join(errors))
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
    if packet.get("status") != "open":
        raise CollectionError("ballots are accepted only while status=open")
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
    roster = _roster(packet)
    entry = next(
        (item for item in roster if isinstance(item, dict) and item.get("voter_id") == handle),
        None,
    )
    if entry is None:
        raise CollectionError(f"{handle} is not on the fixed roster")
    if recusal and choice != "abstain":
        raise CollectionError("a recusal must use choice=abstain")
    votes = packet.setdefault("votes", [])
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
    packet["vote_count"] = len(votes)
    errors = vote_errors(packet)
    if errors:
        raise CollectionError("; ".join(errors))
    return ballot


def tally_packet(packet: dict) -> dict:
    """Close the ballot and publish a tally from the recorded votes."""
    if packet.get("status") not in ("open", "closed"):
        raise CollectionError("only an open packet can be tallied")
    errors = vote_errors(packet)
    if errors:
        raise CollectionError("; ".join(errors))
    ballot = packet.get("ballot") or {}
    labels = {
        option.get("id"): option.get("label")
        for option in ballot.get("options", [])
        if isinstance(option, dict)
    }
    counts = {"keep": 0, "promote": 0, "abstain": 0}
    by_role = {role: {"keep": 0, "promote": 0, "abstain": 0} for role in ROLE_IDS}
    for vote in packet.get("votes", []):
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
        for vote in packet.get("votes", [])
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
    packet["status"] = "closed"
    packet["tally"] = {
        **packet.get("tally", {}),
        "state": "published",
        "counts": counts,
        "by_role": by_role,
        "quorum_met": met,
        "result": result,
    }
    packet["vote_count"] = len(packet.get("votes", []))
    return packet["tally"]


def record_maintainer_decision(
    packet: dict,
    decided_by: str,
    result: str,
    basis: str,
    *,
    signed_at: str | None = None,
) -> dict:
    """Record a single-maintainer decision when no real roster exists."""
    if packet.get("status") not in ("awaiting-votes", "open", "closed"):
        raise CollectionError("a maintainer decision needs an undecided packet")
    if packet.get("votes"):
        raise CollectionError("a maintainer decision cannot override recorded ballots")
    handle = _handle(decided_by)
    if result not in OPTION_IDS[:2]:
        raise CollectionError("result must be a keep or promote option")
    text = basis.strip()
    if not text:
        raise CollectionError("basis must record what was reviewed")
    signed = signed_at or date.today().isoformat()
    packet["status"] = "decided"
    packet["binding"] = True
    packet["default_changed"] = False
    packet["decision"] = {
        "authority": "maintainer",
        "decided_by": handle,
        "decided_at": signed,
        "result": result,
        "community_vote": False,
        "quorum_met": False,
        "basis": text,
        "reviewed_evidence": sorted((packet.get("evidence") or {}).keys()),
    }
    signoff = packet.setdefault("signoff", {})
    signoff["required"] = True
    signoff["state"] = "maintainer-recorded"
    signoff["maintainer"] = {
        "name": handle,
        "role": "maintainer",
        "signed_at": signed,
        "basis": text,
    }
    signoff["release_maintainer"] = None
    signoff["note"] = (
        "A maintainer decision requires the maintainer sign-off only. "
        "A community vote requires both maintainer and release-maintainer sign-offs."
    )
    collection = packet.setdefault("collection", {})
    collection["roster_open"] = False
    collection["ballots_open"] = False
    collection["closed_at"] = signed
    collection["note"] = (
        "No four-person real roster exists. Aliases and same-owner accounts "
        "were not used; the maintainer decision path is active."
    )
    packet["vote_count"] = len(packet.get("votes", []))
    errors = structure_errors(packet) + vote_errors(packet)
    if errors:
        raise CollectionError("; ".join(errors))
    return packet["decision"]


def status(packet: dict) -> dict:
    roster = packet.get("eligibility", {}).get("roster", [])
    decision = packet.get("decision") if isinstance(packet.get("decision"), dict) else {}
    return {
        "packet": packet.get("packet_id"),
        "status": packet.get("status"),
        "roster_status": packet.get("eligibility", {}).get("roster_status"),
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
        "quorum_met": quorum_met(packet),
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

    args = parser.parse_args()
    packet = load(args.packet)
    try:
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
        _save(args.packet, packet)
        print(json.dumps(status(packet), indent=2))
    except CollectionError as error:
        raise SystemExit(f"error: {error}") from error


if __name__ == "__main__":
    main()
