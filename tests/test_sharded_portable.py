"""T38: portable shard export tests."""

import json

import numpy as np
import pytest

from mycelium.store.sharding import ShardedDB


def test_portable_export_writes_manifest_and_mycs3(tmp_path):
    db = ShardedDB(tmp_path / "db", dim=16, shards=2, compact=True)
    keys = [f"d-{i}" for i in range(12)]
    db.put_many(keys, np.random.default_rng(38).normal(size=(12, 16)))
    manifest = db.export_portable(tmp_path / "portable")
    assert manifest["schema"] == "mycelium-shard-portable@1"
    assert manifest["shard_count"] == 2
    assert [entry["count"] for entry in manifest["shards"]] == [5, 7] or sum(
        entry["count"] for entry in manifest["shards"]
    ) == 12
    for entry in manifest["shards"]:
        path = tmp_path / "portable" / entry["file"]
        assert path.exists()
        assert path.read_bytes().startswith(b"MYCS3")
    stored = json.loads((tmp_path / "portable" / "manifest.json").read_text())
    assert stored["spec_hash"] == manifest["spec_hash"]


def test_portable_export_requires_compact_shards(tmp_path):
    db = ShardedDB(tmp_path / "db", dim=16, shards=2)
    with pytest.raises(ValueError, match="compact=True"):
        db.export_portable(tmp_path / "portable")


def test_portable_export_rejects_source_directory(tmp_path):
    db = ShardedDB(tmp_path / "db", dim=16, shards=2, compact=True)
    with pytest.raises(ValueError, match="separate directory"):
        db.export_portable(tmp_path / "db")


def test_node_fanout_reads_the_portable_shard_manifest(tmp_path):
    import shutil
    import subprocess

    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    db = ShardedDB(tmp_path / "db", dim=16, shards=2, compact=True)
    rng = np.random.default_rng(39)
    vectors = rng.normal(size=(12, 16))
    db.put_many([f"n-{i}" for i in range(12)], vectors)
    db.export_portable(tmp_path / "portable")
    query_path = tmp_path / "queries.json"
    query_path.write_text(json.dumps(vectors[:2].tolist()))
    result = subprocess.run(
        [
            "node",
            "integrations/vant/demo/sharded-portable.js",
            "--manifest",
            str(tmp_path / "portable" / "manifest.json"),
            "--queries",
            str(query_path),
        ],
        cwd=__import__("pathlib").Path(__file__).resolve().parent.parent,
        check=True,
        capture_output=True,
        text=True,
    )
    payload = json.loads(result.stdout)
    assert payload["shard_count"] == 2
    assert payload["count"] == 12
    assert payload["results"][0][0] == db.search(vectors[0], k=1)[0].key


def test_portable_manifest_records_lane_and_space(tmp_path):
    db = ShardedDB(
        tmp_path / "lane-db",
        dim=16,
        shards=2,
        compact=True,
        compact_codec="packed-residual-e8",
        compact_bits=6,
        residual_bits=5,
        space="skills@abc123",
    )
    db.put_many(
        [f"lane-{i}" for i in range(8)],
        np.random.default_rng(47).normal(size=(8, 16)),
    )
    manifest = db.export_portable(tmp_path / "lane-portable")
    assert manifest["lane"]["lane_id"] == "e8.v1.d16.b8.q6.r5"
    assert manifest["space"] == "skills@abc123"
    assert all(entry["lane_id"] == manifest["lane"]["lane_id"] for entry in manifest["shards"])
    assert all(entry["spec_hash"] == manifest["lane"]["spec_hash"] for entry in manifest["shards"])


@pytest.mark.parametrize(
    "codec,kernel",
    [
        ("packed-residual-e8-hp", "e8-hp"),
        ("packed-residual-e8-e8", "e8-e8"),
    ],
)
def test_portable_manifest_records_high_precision_lane(tmp_path, codec, kernel):
    db = ShardedDB(
        tmp_path / "high-lane-db",
        dim=16,
        shards=2,
        compact=True,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
    )
    db.put_many(
        [f"high-{i}" for i in range(8)],
        np.random.default_rng(51).normal(size=(8, 16)),
    )
    output = tmp_path / "high-lane-portable"
    manifest = db.export_portable(output)
    assert manifest["lane"]["kernel"] == kernel
    assert manifest["lane"]["lane_id"] == f"{kernel}.v1.d16.b8.q6.r10"
    assert all(entry["lane_id"] == manifest["lane"]["lane_id"] for entry in manifest["shards"])
    reopened = ShardedDB.load_portable(output)
    assert all(
        shard.compact_codec == codec and shard.residual_bits == 10
        for shard in reopened.shards
    )


def test_portable_manifest_rejects_a_different_space(tmp_path):
    db = ShardedDB(
        tmp_path / "space-db",
        dim=16,
        shards=2,
        compact=True,
        space="model-a",
    )
    db.put_many(
        [f"space-{i}" for i in range(8)],
        np.random.default_rng(48).normal(size=(8, 16)),
    )
    output = tmp_path / "space-portable"
    db.export_portable(output)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["space"] = "model-b"
    (output / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="space mismatch"):
        ShardedDB.load_portable(output)


def test_portable_manifest_rejects_a_different_lane_hash(tmp_path):
    db = ShardedDB(tmp_path / "hash-db", dim=16, shards=2, compact=True)
    db.put_many(
        [f"hash-{i}" for i in range(8)],
        np.random.default_rng(49).normal(size=(8, 16)),
    )
    output = tmp_path / "hash-portable"
    db.export_portable(output)
    manifest = json.loads((output / "manifest.json").read_text())
    manifest["lane"]["spec_hash"] = "0" * 64
    (output / "manifest.json").write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="lane mismatch"):
        ShardedDB.load_portable(output)
