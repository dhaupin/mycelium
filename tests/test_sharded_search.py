import json

import numpy as np
import pytest

from mycelium.store.sharding import ShardedDB, ShardedSearch


def _build(root, shards=4, dim=8, compact=False, with_payloads=False):
    database = ShardedDB(
        root, dim=dim, shards=shards, index="flat", compact=compact
    )
    rng = np.random.default_rng(7)
    keys = [f"key-{index:03d}" for index in range(40)]
    vectors = rng.normal(size=(len(keys), dim)).astype(np.float32)
    payloads = (
        [{"group": f"g{index % 3}", "n": index} for index in range(len(keys))]
        if with_payloads
        else None
    )
    try:
        database.put_many(keys, vectors, payloads)
        database.flush()
    finally:
        database.close()
    return database, keys, vectors


def _match_shape(rows):
    return [
        [
            (match.key, match.shard, round(match.distance, 9), match.payload)
            for match in matches
        ]
        for matches in rows
    ]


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
    with pytest.raises(ValueError, match="resident_cache"):
        ShardedSearch(root, resident_shards=1, resident_cache="yes")


def test_sharded_search_default_reloads_each_batch(tmp_path):
    root = tmp_path / "db"
    _, _, vectors = _build(root)
    bounded = ShardedSearch(
        root, resident_shards=1, verify_checksums=False
    )
    try:
        first = bounded.search_batch([vectors[0], vectors[7]], k=4)
        assert bounded.stats()["resident_cache"] is False
        assert bounded.stats()["cached_shards"] == 0
        assert bounded.last_timing["loaded_shards"] == 4
        assert bounded.last_timing["cache_hits"] == 0
        assert bounded.last_timing["cached_shards"] == 0

        second = bounded.search_batch([vectors[0], vectors[7]], k=4)
        assert bounded.last_timing["loaded_shards"] == 4
        assert bounded.last_timing["cache_hits"] == 0
        assert bounded.stats()["cached_shards"] == 0
        assert _match_shape(second) == _match_shape(first)
    finally:
        bounded.close()


def test_sharded_search_resident_cache_reuses_groups_without_changing_results(
    tmp_path,
):
    root = tmp_path / "db"
    _, _, vectors = _build(root, with_payloads=True)
    expected_db = ShardedDB(root, readonly=True)
    uncached = ShardedSearch(
        root, resident_shards=1, search_workers=2, verify_checksums=False
    )
    cached = ShardedSearch(
        root,
        resident_shards=1,
        search_workers=2,
        verify_checksums=False,
        resident_cache=True,
    )
    queries = [vectors[0], vectors[7], vectors[19]]
    where = {"group": "g1"}
    try:
        for batch_queries in (False, True):
            expected = [
                expected_db.search(query, k=5, where=where)
                for query in queries
            ]
            first_uncached = uncached.search_batch(
                queries,
                k=5,
                where=where,
                batch_queries=batch_queries,
            )
            first_cached = cached.search_batch(
                queries,
                k=5,
                where=where,
                batch_queries=batch_queries,
            )
            assert uncached.last_timing["loaded_shards"] == 4
            assert uncached.last_timing["cache_hits"] == 0
            cold = not batch_queries
            assert cached.last_timing["loaded_shards"] == (4 if cold else 0)
            assert cached.last_timing["cache_hits"] == (0 if cold else 4)
            assert cached.stats()["resident_cache"] is True
            assert cached.stats()["cached_shards"] == 4
            assert _match_shape(first_cached) == _match_shape(expected)
            assert _match_shape(first_uncached) == _match_shape(expected)

            repeat_cached = cached.search_batch(
                queries,
                k=5,
                where=where,
                batch_queries=batch_queries,
            )
            assert cached.last_timing["loaded_shards"] == 0
            assert cached.last_timing["cache_hits"] == 4
            assert cached.last_timing["cached_shards"] == 4
            assert _match_shape(repeat_cached) == _match_shape(expected)

        repeated_single = cached.search(vectors[0], k=5, where=where)
        assert cached.last_timing["loaded_shards"] == 0
        assert cached.last_timing["cache_hits"] == 4
        assert _match_shape([repeated_single]) == _match_shape(
            [expected_db.search(vectors[0], k=5, where=where)]
        )
    finally:
        expected_db.close()
        uncached.close()
        cached.close()


def test_sharded_search_resident_cache_verify_and_close(tmp_path):
    root = tmp_path / "db"
    _build(root)
    cached = ShardedSearch(
        root,
        resident_shards=1,
        verify_checksums=True,
        resident_cache=True,
    )
    try:
        cached.search(np.zeros(8, dtype=np.float32), k=2)
        assert cached.stats()["cached_shards"] == 4
        cached.search(np.zeros(8, dtype=np.float32), k=2)
        assert cached.last_timing["loaded_shards"] == 0

        manifest = json.loads((root / "manifest.json").read_text())
        shard = root / manifest["shards"][0]["file"]
        data = bytearray(shard.read_bytes())
        data[-1] ^= 0xFF
        shard.write_bytes(data)
        with pytest.raises(ValueError, match="checksum"):
            cached.verify()
    finally:
        cached.close()

    assert cached._full_cache is None
    assert cached._group_cache == {}
    assert cached.stats()["cached_shards"] == 0
    with pytest.raises(RuntimeError, match="closed"):
        cached.search(np.zeros(8, dtype=np.float32))
