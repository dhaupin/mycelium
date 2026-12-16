import json

import numpy as np
import pytest

from mycelium import MyceliumKV
from mycelium.vector_shard import (
    VectorShardSpec,
    VectorShardedDB,
    partition_records,
    search_vector_shards,
    train_vector_shards,
)


def two_clusters():
    return np.asarray(
        [[0.0, 0.0], [0.1, 0.0], [0.0, 0.1], [10.0, 10.0], [10.1, 10.0], [10.0, 10.1]]
    )


def test_train_is_deterministic_and_partitions_clusters():
    first = train_vector_shards(two_clusters(), 2, seed=7)
    second = train_vector_shards(two_clusters(), 2, seed=7)
    assert first.spec_hash() == second.spec_hash()
    assert first.dim == 2
    assert first.shards == 2
    left = first.shard_for([0, 0])
    right = first.shard_for([10, 10])
    assert left != right
    assert first.route([0, 0], nprobe=1) == [left]
    assert set(first.route([0, 0], nprobe=2)) == {0, 1}


def test_spec_round_trip_and_validation():
    spec = train_vector_shards(two_clusters(), 2, seed=3)
    restored = VectorShardSpec.from_dict(json.loads(json.dumps(spec.to_dict())))
    assert restored.spec_hash() == spec.spec_hash()
    assert restored.shard_for([10, 10]) == spec.shard_for([10, 10])
    with pytest.raises(ValueError, match="nprobe"):
        spec.route([0, 0], nprobe=0)
    with pytest.raises(ValueError, match="nprobe"):
        spec.route([0, 0], nprobe=3)
    with pytest.raises(ValueError, match="dimension"):
        spec.shard_for([0, 0, 0])
    with pytest.raises(ValueError, match="shards"):
        train_vector_shards(two_clusters(), 99)


def test_partition_and_bounded_search():
    spec = train_vector_shards(two_clusters(), 2, seed=4)
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(two_clusters())
    ]
    groups = partition_records(spec, records)
    assert sum(len(group) for group in groups) == len(records)
    shards = []
    for group in groups:
        shard = MyceliumKV(2, auto_flush=False, log=False, fsync=False)
        for key, vector, payload in group:
            shard.put(key, vector, payload)
        shards.append(shard)
    query = [10.0, 10.0]
    expected = spec.shard_for(query)
    hits = search_vector_shards(spec, shards, query, k=2, nprobe=1)
    assert hits
    assert all(hit.shard == expected for hit in hits)
    assert hits[0].key in {"k3", "k4", "k5"}
    assert len(search_vector_shards(spec, shards, query, k=2, nprobe=2)) == 2


def test_parallel_routed_search_matches_sequential():
    spec = train_vector_shards(two_clusters(), 2, seed=4)
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(two_clusters())
    ]
    shards = []
    for group in partition_records(spec, records):
        shard = MyceliumKV(2, auto_flush=False, log=False, fsync=False)
        for key, vector, payload in group:
            shard.put(key, vector, payload)
        shards.append(shard)
    query = [10.0, 10.0]
    sequential = search_vector_shards(spec, shards, query, k=4, nprobe=2)
    parallel = search_vector_shards(
        spec, shards, query, k=4, nprobe=2, search_workers=2
    )
    assert [hit.key for hit in parallel] == [hit.key for hit in sequential]
    assert [hit.shard for hit in parallel] == [hit.shard for hit in sequential]
    assert all(
        abs(a.distance - b.distance) < 1e-9
        for a, b in zip(parallel, sequential)
    )
    with pytest.raises(ValueError, match="search_workers"):
        search_vector_shards(
            spec, shards, query, k=4, nprobe=2, search_workers=0
        )


def test_index_nprobe_is_forwarded_to_each_shard(tmp_path):
    rng = np.random.default_rng(12)
    vectors = rng.normal(size=(400, 8)).astype(np.float32)
    spec = train_vector_shards(vectors[:100], 1, dim=8, seed=12)
    shard = MyceliumKV(
        8, path=tmp_path / "shard.myc", index="ivf", nlist=4, nprobe=4, auto_flush=False
    )
    shard.put_many([f"k{i}" for i in range(len(vectors))], vectors)
    query = vectors[0]
    search_vector_shards(spec, [shard], query, k=5, nprobe=1, index_nprobe=1)
    narrow = shard._index.last_scanned
    search_vector_shards(spec, [shard], query, k=5, nprobe=1, index_nprobe=4)
    wide = shard._index.last_scanned
    assert wide > narrow
    with pytest.raises(ValueError, match="index_nprobe"):
        search_vector_shards(spec, [shard], query, k=5, nprobe=1, index_nprobe=0)


def test_vector_sharded_database_round_trip(tmp_path):
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(two_clusters())
    ]
    db = VectorShardedDB.create(tmp_path / "vdb", records, 2, dim=2, seed=9)
    try:
        assert len(db) == 6
        assert db.get("k0")[1] == {"index": 0}
        assert [hit.key for hit in db.search([10, 10], k=2)] == ["k3", "k4"]
        assert db.search([10, 10], k=0) == []
        with pytest.raises(ValueError, match="non-negative"):
            db.search([10, 10], k=-1)
        db.put("k0", [10, 10], {"index": 0})
        assert db.get("k0")[1] == {"index": 0}
        assert len(db) == 6
    finally:
        db.close()
    loaded = VectorShardedDB.open(tmp_path / "vdb", readonly=True)
    try:
        assert len(loaded) == 6
        assert loaded.get("k0")[0].tolist() == [10.0, 10.0]
        assert [hit.key for hit in loaded.search([10, 10], k=2, nprobe=1)] == [
            "k0",
            "k3",
        ]
        with pytest.raises(PermissionError):
            loaded.put("x", [0, 0])
    finally:
        loaded.close()


def test_put_many_groups_by_shard_and_keeps_last_value(tmp_path):
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(two_clusters())
    ]
    db = VectorShardedDB.create(tmp_path / "vdb", records, 2, dim=2, seed=9)
    try:
        db.put_many(
            ["k0", "k0", "k6"],
            [[0, 0], [10, 10], [0, 0]],
            [{"index": 0}, {"index": 60}, {"index": 6}],
        )
        assert db.get("k0")[0].tolist() == [10.0, 10.0]
        assert db.get("k0")[1] == {"index": 60}
        assert db.get("k6")[1] == {"index": 6}
        assert len(db) == 7
    finally:
        db.close()


def test_compact_vector_shard_reopens_after_boundary_shift(tmp_path):
    rng = np.random.default_rng(3)
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(rng.normal(size=(200, 8)).astype(np.float32))
    ]
    root = tmp_path / "compact-vdb"
    db = VectorShardedDB.create(
        root,
        records,
        4,
        dim=8,
        seed=3,
        compact=True,
        index="flat",
    )
    db.close()
    loaded = VectorShardedDB.open(root, readonly=True)
    try:
        assert len(loaded) == 200
        for key, vector, payload in records:
            assert loaded.get(key)[1] == payload
    finally:
        loaded.close()


def test_vector_shard_manifest_rejects_unsafe_file(tmp_path):
    records = [
        (f"k{index}", vector, {"index": index})
        for index, vector in enumerate(two_clusters())
    ]
    root = tmp_path / "vdb"
    db = VectorShardedDB.create(root, records, 2, dim=2, seed=9)
    db.close()
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["shards"][0]["file"] = "../escape.myc"
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe vector shard file"):
        VectorShardedDB.open(root, readonly=True)


def test_cosine_metric_and_cli(tmp_path):
    from tests.test_cli import run_json

    cosine = train_vector_shards(two_clusters(), 2, metric="cosine", seed=2)
    assert cosine.metric == "cosine"
    assert cosine.route([10, 10], nprobe=1) == [cosine.shard_for([10, 10])]

    vectors = tmp_path / "vectors.jsonl"
    vectors.write_text(
        "\n".join(
            json.dumps({"vector": vector.tolist()}) for vector in two_clusters()
        )
        + "\n"
    )
    spec_path = tmp_path / "spec.json"
    trained = run_json(
        "vector-shard-train",
        "--input",
        vectors,
        "--shards",
        "2",
        "--output",
        spec_path,
        cwd=tmp_path,
    )
    assert trained["spec"]["dim"] == 2
    routed = run_json(
        "vector-shard-route",
        "--spec",
        spec_path,
        "--vector",
        "[10, 10]",
        "--nprobe",
        "1",
        cwd=tmp_path,
    )
    assert routed["shard"] in (0, 1)
    assert routed["route"] == [routed["shard"]]
