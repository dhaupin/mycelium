import json

import numpy as np
import pytest

from mycelium.store.sharding import ShardedDB, ShardedSearch


def _build(root, shards=4, dim=8, compact=False):
    database = ShardedDB(
        root, dim=dim, shards=shards, index="flat", compact=compact
    )
    rng = np.random.default_rng(7)
    keys = [f"key-{index:03d}" for index in range(40)]
    vectors = rng.normal(size=(len(keys), dim)).astype(np.float32)
    try:
        database.put_many(keys, vectors)
        database.flush()
    finally:
        database.close()
    return database, keys, vectors


def test_sharded_search_matches_sharded_db(tmp_path):
    root = tmp_path / "db"
    database, keys, vectors = _build(root)
    expected = ShardedDB(root, readonly=True)
    bounded = ShardedSearch(
        root, resident_shards=1, search_workers=2, verify_checksums=True
    )
    queries = [vectors[0], vectors[7], vectors[19]]
    expected_batch = [expected.search(query, k=5) for query in queries]
    actual_batch = bounded.search_batch(queries, k=5)

    assert len(bounded) == len(expected) == len(keys)
    assert bounded.stats()["resident_shards"] == 1
    assert bounded.verify()["count"] == len(keys)
    for expected_matches, actual_matches in zip(expected_batch, actual_batch):
        assert [(match.key, match.shard) for match in expected_matches] == [
            (match.key, match.shard) for match in actual_matches
        ]
        assert [match.distance for match in expected_matches] == pytest.approx(
            [match.distance for match in actual_matches]
        )
    assert bounded.get(keys[3])[0].tolist() == expected.get(keys[3])[0].tolist()
    assert bounded.last_timing["groups"] == 4
    assert len(bounded.last_query_ms) == 12
    assert len(bounded.last_total_query_ms) == 3

    batched = bounded.search_batch(queries, k=5, batch_queries=True)
    for expected_matches, actual_matches in zip(expected_batch, batched):
        assert [(match.key, match.shard) for match in expected_matches] == [
            (match.key, match.shard) for match in actual_matches
        ]
        assert [match.distance for match in expected_matches] == pytest.approx(
            [match.distance for match in actual_matches]
        )
    assert bounded.last_timing["groups"] == 4
    assert bounded.last_timing["batch_s"] >= 0
    assert bounded.last_batch_ms >= 0
    assert bounded.last_query_ms == []


def test_sharded_search_parallel_group_matches_sequential(tmp_path):
    root = tmp_path / "db"
    _, _, vectors = _build(root)
    sequential = ShardedSearch(root, resident_shards=2, search_workers=1)
    parallel = ShardedSearch(root, resident_shards=2, search_workers=2)
    queries = [vectors[0], vectors[7], vectors[19]]

    expected = sequential.search_batch(queries, k=5)
    actual = parallel.search_batch(queries, k=5)

    assert sequential.last_timing["groups"] == 2
    assert parallel.last_timing["groups"] == 2
    for expected_matches, actual_matches in zip(expected, actual):
        assert [(match.key, match.shard) for match in expected_matches] == [
            (match.key, match.shard) for match in actual_matches
        ]
        assert [match.distance for match in expected_matches] == pytest.approx(
            [match.distance for match in actual_matches]
        )


def test_sharded_search_can_skip_checksum_verification(tmp_path):
    root = tmp_path / "db"
    _build(root)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["shards"][0]["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="checksum"):
        ShardedSearch(root, resident_shards=1).search(np.zeros(8, dtype=np.float32))

    unchecked = ShardedSearch(
        root, resident_shards=1, verify_checksums=False
    )
    assert unchecked.search(np.zeros(8, dtype=np.float32))


def test_sharded_search_rejects_tampered_shard(tmp_path):
    root = tmp_path / "db"
    _build(root)
    manifest = json.loads((root / "manifest.json").read_text())
    shard = root / manifest["shards"][1]["file"]
    data = bytearray(shard.read_bytes())
    data[-1] ^= 0xFF
    shard.write_bytes(data)

    bounded = ShardedSearch(root, resident_shards=1)
    with pytest.raises(ValueError, match="checksum"):
        bounded.search(np.zeros(8, dtype=np.float32))


def test_sharded_search_validates_resident_count(tmp_path):
    root = tmp_path / "db"
    _build(root)
    with pytest.raises(ValueError, match="resident_shards"):
        ShardedSearch(root, resident_shards=0)
    with pytest.raises(ValueError, match="search_workers"):
        ShardedSearch(root, search_workers=0)
