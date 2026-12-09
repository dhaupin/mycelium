"""T54: guard the committed Python fixture used by the Node succession verifier.

The Node test ``tests/succession_portable.test.mjs`` cannot run Python in CI, so
it reads the committed ``labs/data/succession_node`` files. This test re-reads
the same files with the Python reader and fails if ``fixture.json`` drifts from
the committed snapshots.
"""

import hashlib
import json
from pathlib import Path

from experiments.succession_node_fixture import decode_float32
from mycelium.portable_reader import load_portable
from mycelium.store.sharding import ShardedDB

ROOT = Path(__file__).resolve().parent.parent
DIRECTORY = ROOT / "labs/data/succession_node"
FIXTURE = json.loads((DIRECTORY / "fixture.json").read_text(encoding="utf-8"))


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_json(value) -> str:
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(data)


def _decoded_sha256(snapshot) -> str:
    return _sha256_bytes(decode_float32(snapshot).tobytes())


def _ids(matches) -> list[str]:
    return [match.key for match in matches]


def test_single_fixture_matches_python_read():
    record = FIXTURE["single"]
    path = DIRECTORY / record["file"]
    snapshot = load_portable(path, apply_delta=False)
    assert snapshot.count == record["count"] == FIXTURE["dataset"]["count"]
    assert snapshot.keys() == record["keys"]
    assert snapshot.payloads == record["payloads"]
    assert _sha256_json(snapshot.keys()) == record["keys_sha256"]
    assert _sha256_json(snapshot.payloads) == record["payloads_sha256"]
    assert _sha256_bytes(b"".join(snapshot.codes)) == record["codes_sha256"]
    assert _decoded_sha256(snapshot) == record["decoded_sha256"]
    assert _sha256_bytes(path.read_bytes()) == record["file_sha256"]
    for expected in record["top_k"]:
        query = next(item["vector"] for item in FIXTURE["queries"] if item["name"] == expected["query"])
        assert _ids(snapshot.nearest(query, FIXTURE["top_k"])) == expected["ids"]


def test_sharded_fixture_matches_python_read():
    record = FIXTURE["sharded"]
    manifest = json.loads((DIRECTORY / record["manifest"]).read_text(encoding="utf-8"))
    snapshots = []
    for expected, entry in zip(record["shards"], manifest["shards"]):
        path = DIRECTORY / "shards" / expected["file"]
        snapshot = load_portable(path, apply_delta=False)
        snapshots.append(snapshot)
        assert expected["file"] == entry["file"]
        assert snapshot.count == expected["count"] == entry["count"]
        assert snapshot.keys() == expected["keys"]
        assert snapshot.payloads == expected["payloads"]
        assert _sha256_bytes(path.read_bytes()) == expected["file_sha256"] == entry["sha256"]
        assert _sha256_bytes(b"".join(snapshot.codes)) == expected["codes_sha256"]
        assert _decoded_sha256(snapshot) == expected["decoded_sha256"]

    keys = [key for snapshot in snapshots for key in snapshot.keys()]
    payloads = [item for snapshot in snapshots for item in snapshot.payloads]
    assert keys == record["keys"]
    assert payloads == record["payloads"]
    assert _sha256_json(keys) == record["keys_sha256"]
    assert _sha256_json(payloads) == record["payloads_sha256"]

    for expected in record["top_k"]:
        query = next(item["vector"] for item in FIXTURE["queries"] if item["name"] == expected["query"])
        matches = []
        for snapshot in snapshots:
            matches.extend(snapshot.nearest(query, FIXTURE["top_k"]))
        matches.sort(key=lambda match: (match.distance, match.key))
        assert _ids(matches[: FIXTURE["top_k"]]) == expected["ids"]


def test_sharded_fixture_loads_through_the_python_reader():
    record = FIXTURE["sharded"]
    db = ShardedDB.load_portable(DIRECTORY / "shards")
    assert db.readonly
    assert len(db) == record["count"] == FIXTURE["dataset"]["count"]
    assert db.keys() == sorted(record["keys"])
    assert db.dim == FIXTURE["dataset"]["dim"]
    assert db.spec.shards == record["shard_count"]
    for expected in record["top_k"]:
        query = next(item["vector"] for item in FIXTURE["queries"] if item["name"] == expected["query"])
        assert _ids(db.search(query, FIXTURE["top_k"])) == expected["ids"]
