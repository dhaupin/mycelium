"""T80: guard the committed lane-visibility fixtures used by the Node reader.

The Node test ``tests/lane_visibility_node.test.mjs`` cannot run Python in CI, so
it reads the committed ``labs/data/lane_visibility_node`` files. This test
re-reads the same files with the Python reader and fails if ``fixture.json``
drifts from the committed snapshots.
"""

import hashlib
import json
from pathlib import Path

from mycelium.portable_reader import load_portable
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / "labs/data/lane_visibility_node"
FIXTURE = json.loads((DIRECTORY / "fixture.json").read_text(encoding="utf-8"))


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _check_snapshot(name: str) -> None:
    record = FIXTURE[name]
    path = DIRECTORY / record["file"]
    snapshot = load_portable(path, apply_delta=False)
    assert snapshot.count == record["count"] == FIXTURE["dataset"]["count"]
    assert snapshot.dim == record["dim"] == FIXTURE["dataset"]["dim"]
    assert snapshot.codec.codec_id == record["codec"]
    assert snapshot.code_nbytes == record["code_nbytes"]
    assert snapshot.lane_visibility == record["lane_visibility"]
    assert _sha256_file(path) == record["file_sha256"]


def _check_shards(name: str, directory: str) -> None:
    record = FIXTURE[name]
    manifest = json.loads((DIRECTORY / record["manifest"]).read_text(encoding="utf-8"))
    assert manifest["lane_visibility"] == record["lane_visibility"]
    assert manifest["storage"]["lane_visibility"] == record["storage_lane_visibility"]
    assert manifest["shard_count"] == record["shard_count"]
    for expected, entry in zip(record["shards"], manifest["shards"]):
        path = DIRECTORY / directory / expected["file"]
        snapshot = load_portable(path, apply_delta=False)
        assert entry["file"] == expected["file"]
        assert snapshot.count == expected["count"] == entry["count"]
        assert snapshot.lane_visibility == expected["lane_visibility"]
        assert _sha256_file(path) == expected["sha256"] == entry["sha256"]

    db = ShardedDB.load_portable(DIRECTORY / directory)
    assert db.readonly
    assert db.lane_visibility == record["lane_visibility"]
    assert db.dim == record["dim"]
    assert db.spec.shards == record["shard_count"]
    assert len(db) == record["count"]


def test_public_and_private_snapshots_match_python_read():
    _check_snapshot("public")
    _check_snapshot("private")


def test_shard_sets_match_python_read():
    _check_shards("sharded", "shards")
    _check_shards("sharded_private", "shards-private")
