"""Tests for deterministic local shard routing and fanout."""

import json
from pathlib import Path

import numpy as np
import pytest

from mycelium.store.kv import MyceliumKV
from mycelium.store.sharding import ShardSpec, ShardedDB


def _dataset(n=80, dim=16, seed=37):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(6, dim))
    labels = rng.integers(0, 6, size=n)
    return np.asarray([f"doc-{i}" for i in range(n)]), centers[labels] + 0.25 * rng.normal(size=(n, dim))


def test_shard_routing_is_stable_and_distributed(tmp_path):
    spec = ShardSpec(dim=16, shards=8)
    assert spec.shard_for("doc-1") == spec.shard_for("doc-1")
    assert spec.shard_for("doc-1") != spec.shard_for("doc-2") or spec.shards > 1
    assert 0 <= spec.shard_for("doc-1") < 8
    keys, vectors = _dataset(n=100)
    db = ShardedDB(tmp_path, dim=16, shards=8)
    try:
        db.put_many(keys, vectors).flush()
        counts = db.stats()["distribution"]
    finally:
        db.close()
    assert sum(counts) == 100
    assert all(count > 0 for count in counts)


def test_local_shard_search_matches_flat(tmp_path):
    keys, vectors = _dataset()
    db = ShardedDB(tmp_path, dim=16, shards=4)
    db.put_many(keys, vectors)
    flat = MyceliumKV(16, index="flat")
    flat.put_many(keys, vectors)
    query = vectors[0]
    sharded = db.search(query, k=10)
    expected = flat.nearest(query, k=10)
    assert [match.key for match in sharded] == [match.key for match in expected]
    assert all(abs(a.distance - b.distance) < 1e-9 for a, b in zip(sharded, expected))
    assert all(0 <= match.shard < 4 for match in sharded)
    db.close()


def test_sharded_parallel_search_matches_sequential(tmp_path):
    keys, vectors = _dataset()
    db = ShardedDB(tmp_path, dim=16, shards=4, search_workers=4)
    db.put_many(keys, vectors)
    query = vectors[0]
    parallel = db.search(query, k=10)
    sequential = db.search(query, k=10, search_workers=1)
    assert [match.key for match in parallel] == [
        match.key for match in sequential
    ]
    assert [match.shard for match in parallel] == [
        match.shard for match in sequential
    ]
    assert all(
        abs(a.distance - b.distance) < 1e-9
        for a, b in zip(parallel, sequential)
    )
    db.close()
    with pytest.raises(ValueError, match="search_workers"):
        ShardedDB(tmp_path / "bad", dim=16, shards=2, search_workers=0)


def test_sharded_batch_search_matches_per_query(tmp_path):
    keys, vectors = _dataset()
    db = ShardedDB(tmp_path, dim=16, shards=4, search_workers=4)
    db.put_many(keys, vectors)
    queries = vectors[:6]
    batched = db.search_batch(queries, k=7, batch_queries=True)
    per_query = [db.search(query, k=7) for query in queries]
    fallback = db.search_batch(queries, k=7)
    assert len(batched) == len(queries)
    for batch, single, default in zip(batched, per_query, fallback):
        assert [match.key for match in batch] == [match.key for match in single]
        assert [match.key for match in default] == [match.key for match in single]
        assert [match.shard for match in batch] == [match.shard for match in single]
        assert all(
            abs(a.distance - b.distance) < 1e-9
            for a, b in zip(batch, single)
        )
    assert db.search_batch([], k=7) == []
    db.close()


def test_sharded_batch_search_parallel_matches_sequential(tmp_path, monkeypatch):
    monkeypatch.setattr("mycelium.store.sharding._FANOUT_MIN_WORK", 0)
    keys, vectors = _dataset()
    db = ShardedDB(tmp_path, dim=16, shards=4, search_workers=4)
    db.put_many(keys, vectors)
    queries = vectors[:6]
    parallel = db.search_batch(queries, k=7, batch_queries=True)
    sequential = db.search_batch(
        queries, k=7, search_workers=1, batch_queries=True
    )
    assert [[match.key for match in row] for row in parallel] == [
        [match.key for match in row] for row in sequential
    ]
    assert [[match.shard for match in row] for row in parallel] == [
        [match.shard for match in row] for row in sequential
    ]
    with pytest.raises(ValueError, match="batch_queries"):
        db.search_batch(queries, batch_queries=1)
    with pytest.raises(ValueError, match="search_workers"):
        db.search_batch(queries, search_workers=0)
    db.close()


def test_sharded_flush_reload_and_delete(tmp_path):
    keys, vectors = _dataset()
    db = ShardedDB(tmp_path, dim=16, shards=4)
    try:
        db.put(keys[0], vectors[0], {"title": "first"})
        db.put_many(keys[1:], vectors[1:]).flush()
    finally:
        db.close()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert manifest["schema"] == "mycelium-shard-manifest@1"
    assert len(manifest["shards"]) == 4

    loaded = ShardedDB(tmp_path, dim=16)
    try:
        assert len(loaded) == len(keys)
        assert loaded.get(keys[0])[1] == {"title": "first"}
        loaded.delete(keys[0]).flush()
    finally:
        loaded.close()
    with ShardedDB(tmp_path) as reopened:
        assert keys[0] not in reopened


def test_shard_checksum_rejects_corruption(tmp_path):
    keys, vectors = _dataset(n=8)
    db = ShardedDB(tmp_path, dim=16, shards=2)
    try:
        db.put_many(keys, vectors).flush()
    finally:
        db.close()
    shard = sorted(tmp_path.glob("shard-*.myc"))[0]
    shard.write_bytes(shard.read_bytes() + b"corrupt")
    with pytest.raises(ValueError, match="checksum"):
        ShardedDB(tmp_path, dim=16)


def test_shard_manifest_rejects_an_unsafe_shard_path(tmp_path):
    keys, vectors = _dataset(n=8)
    db = ShardedDB(tmp_path, dim=16, shards=2)
    try:
        db.put_many(keys, vectors).flush()
    finally:
        db.close()
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    manifest["shards"][0]["file"] = "../manifest.json"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe shard file"):
        ShardedDB(tmp_path, dim=16)


def test_shard_batch_size_mismatch_is_rejected(tmp_path):
    db = ShardedDB(tmp_path, dim=16, shards=2)
    try:
        with pytest.raises(ValueError, match="keys must match"):
            db.put_many(["one", "two"], np.zeros((1, 16)))
    finally:
        db.close()
