"""C1: community records round-trip through MyceliumDB and one public MYCS3."""

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from experiments.community_store import (
    CommunityError,
    DIM,
    POINTER_NAME,
    SNAPSHOT_NAME,
    build_community,
    build_records,
    verify_community,
)
from mycelium import MyceliumDB
from mycelium.portable import read_manifest
from mycelium.portable_reader import load_portable

ROOT = Path(__file__).resolve().parents[1]


def _committed() -> Path:
    return ROOT / "labs" / "data" / "community"


def test_records_cover_the_contract_and_do_not_invent_voters():
    records, metadata = build_records(ROOT)
    keys = [f"{record['type']}/{record['id']}" for record in records]
    assert len(keys) == len(set(keys)) == metadata["record_count"]
    assert {"proposal", "role", "ballot", "decision", "signoff", "submission", "receipt"} <= set(metadata["types"])
    decision = [record for record in records if record["type"] == "decision"][0]["data"]
    assert decision["authority"] == "maintainer"
    store = [record for record in records if record["type"] == "store"][0]["data"]
    assert store["roster_status"] == "collecting"
    assert store["collection"]["roster_open"] is True
    assert store["collection"]["ballots_open"] is False
    assert not [record for record in records if record["type"] in {"roster", "vote"}]
    synthetic = [record for record in records if record["synthetic"]]
    assert synthetic
    assert all(record["type"] == "evidence" for record in synthetic)


def test_records_round_trip_through_myceliumdb_with_filters(tmp_path):
    records, _ = build_records(ROOT)
    records.sort(key=lambda record: f"{record['type']}/{record['id']}")
    db_path = tmp_path / "community.db"
    output = tmp_path / "community.mycs"
    keys = [f"{record['type']}/{record['id']}" for record in records]
    vectors = np.zeros((len(records), DIM), dtype=float)

    with MyceliumDB.open(db_path, dim=DIM, compact=True, lane_visibility="public", fsync=False) as db:
        db.put_many(keys, vectors, records)
        db.flush()
        assert db.count(where={"type": "proposal"}) == 1
        assert db.count(prefix="role/") == 4
        assert [item.payload["type"] for item in db.scan(prefix="proposal/").items] == ["proposal"]
        assert db.stats()["lane_visibility"] == "public"
        db.export_portable(output, created="2026-12-09")

    loaded = load_portable(output)
    assert loaded.count == len(records)
    assert loaded.lane_visibility == "public"
    assert list(loaded.keys()) == keys
    manifest = read_manifest(output)
    assert manifest["created"] == "2026-12-09"
    assert manifest["count"] == len(records)


def test_committed_snapshot_matches_current_sources():
    records, metadata = build_records(ROOT)
    pointer = json.loads((_committed() / POINTER_NAME).read_text(encoding="utf-8"))
    assert pointer["record_count"] == len(records)
    assert pointer["source_hashes"] == metadata["source_hashes"]
    report = verify_community(_committed())
    assert report["ok"] is True
    assert report["record_count"] == len(records)
    assert report["snapshot_bytes"] == (_committed() / SNAPSHOT_NAME).stat().st_size


def test_committed_snapshot_records_match_current_sources():
    records, _ = build_records(ROOT)
    loaded = load_portable(_committed() / SNAPSHOT_NAME)
    payloads = [payload for _, _, payload in loaded.items()]
    expected = sorted(records, key=lambda record: f"{record['type']}/{record['id']}")
    assert payloads == expected


def test_build_is_deterministic(tmp_path):
    first = build_community(out_dir=tmp_path / "first", write_receipt=False)
    second = build_community(out_dir=tmp_path / "second", write_receipt=False)
    assert first["snapshot"]["sha256"] == second["snapshot"]["sha256"]
    assert (tmp_path / "first" / SNAPSHOT_NAME).read_bytes() == (
        tmp_path / "second" / SNAPSHOT_NAME
    ).read_bytes()


def test_build_records_rejects_an_invalid_packet(tmp_path):
    packet = json.loads((ROOT / "labs/data/lane_vote_packet.json").read_text(encoding="utf-8"))
    packet["tally"]["counts"]["keep"] = 99
    (tmp_path / "labs/data").mkdir(parents=True)
    (tmp_path / "labs/data/lane_vote_packet.json").write_text(
        json.dumps(packet), encoding="utf-8"
    )
    for rel in packet["evidence"].values():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("{}", encoding="utf-8")
    with pytest.raises(CommunityError, match="not published"):
        build_records(tmp_path)


def test_tampered_snapshot_fails_closed(tmp_path):
    source = _committed() / SNAPSHOT_NAME
    data = bytearray(source.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target = tmp_path / SNAPSHOT_NAME
    target.write_bytes(data)
    with pytest.raises(ValueError):
        load_portable(target)


def test_stale_pointer_fails_closed(tmp_path):
    shutil.copyfile(_committed() / SNAPSHOT_NAME, tmp_path / SNAPSHOT_NAME)
    pointer = json.loads((_committed() / POINTER_NAME).read_text(encoding="utf-8"))
    pointer["snapshot_sha256"] = "0" * 64
    (tmp_path / POINTER_NAME).write_text(json.dumps(pointer), encoding="utf-8")
    with pytest.raises(CommunityError, match="stale|tampered"):
        verify_community(tmp_path)
