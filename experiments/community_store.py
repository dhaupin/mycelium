"""C1: store the community objects in MyceliumDB and export one read-only snapshot.

The community layer is deliberately small. The T52 decision packet is the source
for the proposal, roles, ballot, decision, quorum, sign-off, and evidence
records. The packet records a maintainer decision and open roster collection;
no roster or ballots exist until real people join. This module validates the
packet before publishing and does not invent voters or votes.

Run:
    python -m experiments.community_store

Outputs (default run also copies the three files to web/public/data/community):
    labs/data/community/community.mycs
    labs/data/community/community.manifest.json
    labs/data/community/community_receipt.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from experiments.lane_vote_packet import structure_errors, vote_errors
from mycelium import MyceliumDB
from mycelium.portable import read_snapshot
from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "labs" / "data"
DEFAULT_OUT = DATA / "community"
PUBLIC_OUT = ROOT / "web" / "public" / "data" / "community"
PACKET = DATA / "lane_vote_packet.json"
SUBMISSION = DATA / "lane_worker_submission.json"
GATE = DATA / "lane_gate.json"
NODE_CONFORMANCE = DATA / "lane_node_conformance.json"

DIM = 8
RECORD_SCHEMA = "mycelium-community-record@1"
STORE_SCHEMA = "mycelium-community-store@1"
POINTER_SCHEMA = "mycelium-community-pointer@1"
RECEIPT_SCHEMA = "mycelium-community-receipt@1"
SNAPSHOT_NAME = "community.mycs"
POINTER_NAME = "community.manifest.json"
RECEIPT_NAME = "community_receipt.json"


class CommunityError(ValueError):
    """A community store or public snapshot failed a contract check."""


def _read_json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise CommunityError(f"cannot read {path}: {error}") from error
    if not isinstance(value, dict):
        raise CommunityError(f"{path} must contain a JSON object")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _record(
    kind: str,
    record_id: str,
    status: str,
    source: str,
    data: Any,
    *,
    generated: str,
    synthetic: bool = False,
) -> dict:
    return {
        "schema": RECORD_SCHEMA,
        "type": kind,
        "id": record_id,
        "status": status,
        "source": source,
        "generated": generated,
        "synthetic": synthetic,
        "data": data,
    }


def build_records(root: Path = ROOT) -> tuple[list[dict], dict]:
    """Return deterministic community records and their source metadata."""
    packet_path = root / "labs/data/lane_vote_packet.json"
    packet = _read_json(packet_path)
    errors = structure_errors(packet, root=root) + vote_errors(packet)
    if errors:
        raise CommunityError("lane vote packet is invalid: " + "; ".join(errors))
    generated = str(packet.get("created") or "2026-12-12")
    records: list[dict] = []
    seen: set[str] = set()

    def add(kind: str, record_id: str, status: str, source: Path | str, data: Any, *, synthetic: bool = False) -> None:
        key = f"{kind}/{record_id}"
        if key in seen:
            raise CommunityError(f"duplicate community record: {key}")
        seen.add(key)
        records.append(
            _record(
                kind,
                record_id,
                status,
                str(source),
                data,
                generated=generated,
                synthetic=synthetic,
            )
        )

    add(
        "store",
        "community",
        str(packet.get("status") or "unknown"),
        "labs/data/lane_vote_packet.json",
        {
            "schema": STORE_SCHEMA,
            "packet_id": packet.get("packet_id"),
            "status": packet.get("status"),
            "binding": bool(packet.get("binding")),
            "default_changed": bool(packet.get("default_changed")),
            "vote_count": int(packet.get("vote_count") or 0),
            "collection": packet.get("collection") or {},
            "roster_status": packet.get("eligibility", {}).get("roster_status"),
            "decision": packet.get("decision") or {},
            "source": "labs/data/lane_vote_packet.json",
        },
    )

    for role in packet.get("roles", []):
        if not isinstance(role, dict) or not role.get("id"):
            raise CommunityError("packet roles must be objects with an id")
        add("role", str(role["id"]), "active", "labs/data/lane_vote_packet.json", role)

    for observer in packet.get("observers", []):
        if not isinstance(observer, dict) or not observer.get("id"):
            raise CommunityError("packet observers must be objects with an id")
        add("observer", str(observer["id"]), "advisory", "labs/data/lane_vote_packet.json", observer)

    proposal = packet.get("proposal")
    if not isinstance(proposal, dict) or not proposal.get("id"):
        raise CommunityError("packet proposal is missing an id")
    add("proposal", str(proposal["id"]), str(packet.get("status") or "unknown"), "labs/data/lane_vote_packet.json", proposal)

    ballot = packet.get("ballot")
    if not isinstance(ballot, dict):
        raise CommunityError("packet ballot is missing")
    add("ballot", "lane-default", "defined", "labs/data/lane_vote_packet.json", ballot)

    for name in ("quorum", "tally", "authority", "signoff", "conflict_of_interest"):
        value = packet.get(name)
        if isinstance(value, dict):
            add(name, "current", "recorded", "labs/data/lane_vote_packet.json", value)

    decision = packet.get("decision")
    if isinstance(decision, dict):
        add(
            "decision",
            "lane-default",
            str(decision.get("result") or "recorded"),
            "labs/data/lane_vote_packet.json",
            decision,
        )

    for entry in packet.get("eligibility", {}).get("roster", []):
        if not isinstance(entry, dict) or not entry.get("voter_id"):
            raise CommunityError("roster entries must be objects with a voter_id")
        add("roster", str(entry["voter_id"]), "eligible", "labs/data/lane_vote_packet.json", entry)

    for vote in packet.get("votes", []):
        if not isinstance(vote, dict) or not vote.get("voter_id"):
            raise CommunityError("votes must be objects with a voter_id")
        add("vote", str(vote["voter_id"]), "cast", "labs/data/lane_vote_packet.json", vote)

    evidence = packet.get("evidence")
    if not isinstance(evidence, dict):
        raise CommunityError("packet evidence is missing")
    for name, path in evidence.items():
        source = root / path
        add(
            "evidence",
            str(name),
            "available" if source.exists() else "missing",
            path,
            {
                "path": path,
                "sha256": _sha256(source) if source.exists() else None,
                "synthetic": name == "simulated_panel",
            },
            synthetic=name == "simulated_panel",
        )

    submission_path = root / "labs/data/lane_worker_submission.json"
    if submission_path.exists():
        submission = _read_json(submission_path)
        spec_hash = str(submission.get("spec_hash") or "unknown")
        add(
            "submission",
            f"lane-worker-{spec_hash[:12]}",
            "recorded",
            "labs/data/lane_worker_submission.json",
            submission,
        )

    gate_path = root / "labs/data/lane_gate.json"
    if gate_path.exists():
        gate = _read_json(gate_path)
        add("receipt", "lane-gate", "recorded", "labs/data/lane_gate.json", gate)

    node_path = root / "labs/data/lane_node_conformance.json"
    if node_path.exists():
        node = _read_json(node_path)
        add("receipt", "lane-node-conformance", "recorded", "labs/data/lane_node_conformance.json", node)

    metadata = {
        "generated": generated,
        "packet_id": packet.get("packet_id"),
        "status": packet.get("status"),
        "binding": bool(packet.get("binding")),
        "record_count": len(records),
        "types": sorted({record["type"] for record in records}),
        "source_hashes": {
            "labs/data/lane_vote_packet.json": _sha256(packet_path),
            "labs/data/lane_worker_submission.json": _sha256(submission_path) if submission_path.exists() else None,
            "labs/data/lane_gate.json": _sha256(gate_path) if gate_path.exists() else None,
            "labs/data/lane_node_conformance.json": _sha256(node_path) if node_path.exists() else None,
        },
    }
    return records, metadata


def _vectors(count: int) -> list[list[float]]:
    # Community records are payload-first. A zero vector keeps the store small
    # while still exercising the compact codec and portable snapshot path.
    return [[0.0] * DIM for _ in range(count)]


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def verify_community(out_dir: Path = DEFAULT_OUT) -> dict:
    """Verify the committed pointer, checksum, schema, and record envelopes."""
    out_dir = Path(out_dir)
    pointer_path = out_dir / POINTER_NAME
    snapshot_path = out_dir / SNAPSHOT_NAME
    pointer = _read_json(pointer_path)
    if pointer.get("schema") != POINTER_SCHEMA:
        raise CommunityError("community pointer schema is not supported")
    if not snapshot_path.is_file():
        raise CommunityError("community snapshot is missing")
    actual = _sha256(snapshot_path)
    expected = str(pointer.get("snapshot_sha256") or "")
    if not expected or actual != expected:
        raise CommunityError("community snapshot is stale or tampered")
    if int(pointer.get("snapshot_bytes", -1)) != snapshot_path.stat().st_size:
        raise CommunityError("community snapshot size does not match its pointer")
    manifest, _, magic = read_snapshot(snapshot_path)
    if magic != b"MYCS3\n":
        raise CommunityError("community snapshot must be MYCS3")
    if manifest.get("lane_visibility") != "public":
        raise CommunityError("community snapshot must be public")
    if int(manifest.get("count", -1)) != int(pointer.get("record_count", -2)):
        raise CommunityError("community snapshot count does not match its pointer")
    snapshot = load_portable(snapshot_path)
    records = []
    for key, _, payload in snapshot.items():
        if not isinstance(payload, dict) or payload.get("schema") != RECORD_SCHEMA:
            raise CommunityError(f"community record {key!r} has the wrong schema")
        if not payload.get("type") or not payload.get("id"):
            raise CommunityError(f"community record {key!r} is missing type or id")
        records.append(payload)
    if len(records) != int(pointer.get("record_count", -2)):
        raise CommunityError("community record count does not match its pointer")
    return {
        "ok": True,
        "snapshot": str(snapshot_path),
        "snapshot_sha256": actual,
        "snapshot_bytes": snapshot_path.stat().st_size,
        "record_count": len(records),
        "generated": pointer.get("generated"),
        "types": sorted({record["type"] for record in records}),
        "source_hashes": pointer.get("source_hashes", {}),
    }


def build_community(
    root: Path = ROOT,
    out_dir: Path = DEFAULT_OUT,
    *,
    write_receipt: bool = True,
    public_dir: Path | None = None,
) -> dict:
    """Build the DB, export the public MYCS3, and verify the result."""
    root = Path(root)
    out_dir = Path(out_dir)
    records, metadata = build_records(root)
    records.sort(key=lambda record: f"{record['type']}/{record['id']}")
    out_dir.mkdir(parents=True, exist_ok=True)
    snapshot_path = out_dir / SNAPSHOT_NAME

    with tempfile.TemporaryDirectory(prefix="mycelium-community-") as temporary:
        db_path = Path(temporary) / "community.db"
        with MyceliumDB.open(
            db_path,
            dim=DIM,
            compact=True,
            lane_visibility="public",
            fsync=False,
        ) as db:
            keys = [f"{record['type']}/{record['id']}" for record in records]
            db.put_many(keys, _vectors(len(records)), records)
            db.flush()
            verify = db.verify()
            export = db.export_portable(snapshot_path, created=metadata["generated"])

    # Read the public artifact back through the portable reader. This is the
    # same path a static page or another runtime uses.
    loaded = load_portable(snapshot_path)
    round_trip = list(loaded.items())
    keys_match = [key for key, _, _ in round_trip] == sorted(
        f"{record['type']}/{record['id']}" for record in records
    )
    if not keys_match:
        raise CommunityError("community snapshot round-trip changed the key order")
    if [payload for _, _, payload in round_trip] != sorted(
        records, key=lambda record: f"{record['type']}/{record['id']}"
    ):
        raise CommunityError("community snapshot round-trip changed a payload")

    pointer = {
        "schema": POINTER_SCHEMA,
        "snapshot": SNAPSHOT_NAME,
        "snapshot_sha256": _sha256(snapshot_path),
        "snapshot_bytes": snapshot_path.stat().st_size,
        "record_count": len(records),
        "generated": metadata["generated"],
        "store_schema": STORE_SCHEMA,
        "record_schema": RECORD_SCHEMA,
        "packet_id": metadata["packet_id"],
        "status": metadata["status"],
        "binding": metadata["binding"],
        "types": metadata["types"],
        "source_hashes": metadata["source_hashes"],
    }
    _write_json(out_dir / POINTER_NAME, pointer)

    verify_summary = {
        name: verify.get(name)
        for name in (
            "ok",
            "degraded",
            "dim",
            "count",
            "index",
            "compact",
            "codec",
            "keys_ok",
            "vectors_ok",
            "payloads_ok",
            "codes_ok",
        )
    }
    receipt = {
        "schema": RECEIPT_SCHEMA,
        "command": "python -m experiments.community_store",
        "generated": metadata["generated"],
        "source": "labs/data/lane_vote_packet.json",
        "snapshot": {
            "path": f"labs/data/community/{SNAPSHOT_NAME}",
            "sha256": pointer["snapshot_sha256"],
            "bytes": pointer["snapshot_bytes"],
            "record_count": pointer["record_count"],
            "lane_visibility": export["lane_visibility"],
        },
        "store": {
            "dim": DIM,
            "count": len(records),
            "verify": verify_summary,
            "round_trip": {
                "count": len(round_trip),
                "keys_match": keys_match,
            },
        },
        "checks": {
            "snapshot_checksum": True,
            "pointer": True,
            "tamper_rejected": False,
            "stale_rejected": False,
        },
    }

    # A byte flip must fail closed before the page can use it.
    tampered = out_dir / ".community-tampered.mycs"
    data = bytearray(snapshot_path.read_bytes())
    data[len(data) // 2] ^= 0xFF
    tampered.write_bytes(data)
    try:
        load_portable(tampered)
    except ValueError:
        receipt["checks"]["tamper_rejected"] = True
    finally:
        tampered.unlink(missing_ok=True)

    # A stale pointer must fail the same way.
    stale_pointer = dict(pointer)
    stale_pointer["snapshot_sha256"] = "0" * 64
    stale_dir = out_dir / ".community-stale"
    stale_dir.mkdir(exist_ok=True)
    try:
        (stale_dir / SNAPSHOT_NAME).write_bytes(snapshot_path.read_bytes())
        _write_json(stale_dir / POINTER_NAME, stale_pointer)
        try:
            verify_community(stale_dir)
        except CommunityError:
            receipt["checks"]["stale_rejected"] = True
    finally:
        for child in stale_dir.iterdir():
            child.unlink()
        stale_dir.rmdir()

    if not all(receipt["checks"].values()):
        raise CommunityError("community snapshot failed a tamper or stale check")
    if write_receipt:
        _write_json(out_dir / RECEIPT_NAME, receipt)
    if public_dir is not None:
        public_dir.mkdir(parents=True, exist_ok=True)
        for name in (SNAPSHOT_NAME, POINTER_NAME, RECEIPT_NAME):
            shutil.copyfile(out_dir / name, public_dir / name)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--no-receipt", action="store_true")
    args = parser.parse_args()
    public_dir = PUBLIC_OUT if args.out == DEFAULT_OUT and not args.no_receipt else None
    receipt = build_community(
        out_dir=args.out,
        write_receipt=not args.no_receipt,
        public_dir=public_dir,
    )
    print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
