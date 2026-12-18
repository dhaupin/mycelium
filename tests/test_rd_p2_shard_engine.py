"""Regression tests for sharding and search."""

import json
import os
from pathlib import Path

import numpy as np
import pytest

from mycelium.store import l2
from mycelium.store.locking import DatabaseLockedError
from mycelium.store.sharding import ShardedDB, ShardedSearch
from mycelium.vector_shard import VectorShardedDB, train_vector_shards


def _build(root: Path, keys=("key-000", "key-001", "key-002", "key-003"), dim=4):
    database = ShardedDB(root, dim=dim, shards=2)
    rng = np.random.default_rng(7)
    vectors = rng.normal(size=(len(keys), dim)).astype(np.float32)
    database.put_many(list(keys), vectors)
    database.flush()
    database.close()
    return database, vectors


def _crash(database):
    """Drop the process lock without flushing, like a killed writer."""
    database._lock.release()
    database._lock = None
    database._closed = True


def test_readonly_sharded_db_does_not_truncate_torn_wal(tmp_path):
    root = tmp_path / "db"
    _build(root)
    wal = root / "shard-000.myc.wal"
    wal.write_bytes(b"\x01\x02\x03")
    before = wal.read_bytes()

    readonly = ShardedDB(root, readonly=True)
    try:
        assert wal.read_bytes() == before
    finally:
        readonly.close()


def test_sharded_search_does_not_truncate_torn_wal(tmp_path):
    root = tmp_path / "db"
    _build(root)
    wal = root / "shard-000.myc.wal"
    wal.write_bytes(b"\x01\x02\x03")
    before = wal.read_bytes()

    bounded = ShardedSearch(root, resident_shards=1)
    bounded.search(np.zeros(4, dtype=np.float32), k=2)

    assert wal.read_bytes() == before


def test_pending_wal_after_crash_is_recoverable(tmp_path):
    root = tmp_path / "db"
    database = ShardedDB(root, dim=4, shards=2)
    database.put_many(["a", "b"], np.zeros((2, 4), dtype=np.float32))
    database.flush()
    database.put("pending-key", np.ones(4, dtype=np.float32))
    shard = database.shard_for("pending-key")
    wal = root / f"shard-{shard:03d}.myc.wal"
    assert wal.stat().st_size > 0
    _crash(database)

    reopened = ShardedDB(root)
    try:
        assert "pending-key" in reopened
        vector, _ = reopened.get("pending-key")
        assert np.array_equal(vector, np.ones(4, dtype=np.float32))
    finally:
        reopened.close()

    readonly = ShardedDB(root, readonly=True)
    try:
        assert "pending-key" in readonly
    finally:
        readonly.close()

    bounded = ShardedSearch(root, resident_shards=1)
    vector, _ = bounded.get("pending-key")
    assert np.array_equal(vector, np.ones(4, dtype=np.float32))


def test_sharded_count_mismatch_is_rejected_even_with_pending_wal(tmp_path):
    root = tmp_path / "db"
    database = ShardedDB(root, dim=4, shards=2)
    database.put_many(["a", "b"], np.zeros((2, 4), dtype=np.float32))
    database.flush()
    database.put("pending-key", np.ones(4, dtype=np.float32))
    shard = database.shard_for("pending-key")
    assert (root / f"shard-{shard:03d}.myc.wal").stat().st_size > 0
    _crash(database)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["shards"][shard]["count"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="count mismatch"):
        ShardedDB(root)
    bounded = ShardedSearch(root, resident_shards=2)
    try:
        with pytest.raises(ValueError, match="count mismatch"):
            bounded.search(np.zeros(4, dtype=np.float32), k=2)
    finally:
        bounded.close()


def test_sharded_flush_failure_preserves_previous_generation(tmp_path, monkeypatch):
    root = tmp_path / "db"
    database = ShardedDB(root, dim=4, shards=2)
    database.put_many(["a", "b", "c", "d"], np.zeros((4, 4), dtype=np.float32))
    database.flush()
    database.put("a", np.ones(4, dtype=np.float32))

    real_replace = os.replace

    def fail_manifest_replace(source, target):
        if Path(target).name == "manifest.json":
            raise OSError("simulated crash before manifest replace")
        return real_replace(source, target)

    manifest_before = (root / "manifest.json").read_bytes()
    old_snapshots = {
        path.name: path.read_bytes() for path in root.glob("shard-*.myc")
    }
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_manifest_replace)
        with pytest.raises(OSError, match="simulated crash"):
            database.flush()
    assert (root / "manifest.json").read_bytes() == manifest_before
    assert {
        path.name: path.read_bytes() for path in root.glob("shard-*.myc")
    } == old_snapshots
    _crash(database)

    reopened = ShardedDB(root, readonly=True)
    try:
        assert reopened.keys() == ["a", "b", "c", "d"]
        vector, _ = reopened.get("a")
        # The previous snapshot is intact and the acknowledged put WAL frame
        # replays even though the manifest replace failed.
        assert np.array_equal(vector, np.ones(4, dtype=np.float32))
    finally:
        reopened.close()


def test_concurrent_sharded_writers_do_not_lose_data_or_are_blocked(tmp_path):
    root = tmp_path / "db"
    first = ShardedDB(root, dim=4, shards=2)
    first.put_many(["a", "b"], np.zeros((2, 4), dtype=np.float32))
    first.flush()
    second = None
    try:
        try:
            second = ShardedDB(root, dim=4, shards=2)
        except DatabaseLockedError:
            return
        second.put("from-second", np.ones(4, dtype=np.float32))
        second.flush()
        first.put("from-first", np.ones(4, dtype=np.float32))
        first.flush()
        reopened = ShardedDB(root, readonly=True)
        try:
            keys = set(reopened.keys())
        finally:
            reopened.close()
        assert {"from-second", "from-first"} <= keys
    finally:
        if second is not None:
            second.close()
        first.close()


def test_l2_many_ties_follow_row_index_order(monkeypatch):
    monkeypatch.setattr(l2._native, "nearest_l2", lambda *args: None)
    matrix = np.zeros((600, 4), dtype=np.float32)
    query = np.zeros(4, dtype=np.float32)
    ids, distances = l2.nearest_arrays(matrix, query, 10)
    assert ids.tolist() == list(range(10))
    assert distances.tolist() == [0.0] * 10


def test_readonly_vector_sharded_db_does_not_truncate_torn_wal(tmp_path):
    root = tmp_path / "vectors"
    rng = np.random.default_rng(0)
    vectors = rng.normal(size=(20, 4)).astype(np.float32)
    spec = train_vector_shards(vectors, 2, dim=4, seed=0)
    database = VectorShardedDB(root, spec=spec)
    database.put_many([f"k{i}" for i in range(len(vectors))], vectors)
    database.flush()
    database.close()
    wal = root / "shard-000.myc.wal"
    wal.write_bytes(b"\x01\x02\x03")
    before = wal.read_bytes()

    readonly = VectorShardedDB(root, readonly=True)
    try:
        assert wal.read_bytes() == before
    finally:
        readonly.close()


def test_vector_sharded_writers_are_blocked(tmp_path):
    root = tmp_path / "vectors"
    rng = np.random.default_rng(0)
    vectors = rng.normal(size=(20, 4)).astype(np.float32)
    spec = train_vector_shards(vectors, 2, dim=4, seed=0)
    first = VectorShardedDB(root, spec=spec)
    first.put_many([f"k{i}" for i in range(len(vectors))], vectors)
    first.flush()
    try:
        with pytest.raises(DatabaseLockedError):
            VectorShardedDB(root, spec=spec)
    finally:
        first.close()


def test_sharded_search_rejects_symlinked_shard_file(tmp_path):
    root = tmp_path / "db"
    _build(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    shard = root / manifest["shards"][0]["file"]
    outside = tmp_path / "outside.myc"
    outside.write_bytes(shard.read_bytes())
    shard.unlink()
    shard.symlink_to(outside)

    with pytest.raises(ValueError):
        ShardedSearch(root, resident_shards=1).search(
            np.zeros(4, dtype=np.float32), k=2
        )


def test_sharded_search_rejects_malformed_manifest_fields(tmp_path):
    root = tmp_path / "bad-id"
    _build(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["shards"][0]["id"] = 0.5
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        ShardedSearch(root, resident_shards=1)

    root = tmp_path / "bad-count"
    _build(root)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    manifest["shards"][0]["count"] = None
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError):
        ShardedSearch(root, resident_shards=1)
