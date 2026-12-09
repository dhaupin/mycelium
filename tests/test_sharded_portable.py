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
