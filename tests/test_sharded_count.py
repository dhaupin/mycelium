"""T73: bounded counts across local shards."""

import tempfile
from pathlib import Path

import pytest

from mycelium.store.sharding import ShardedDB

KEYS = [f"doc-{index:04d}" for index in range(10)]


def _seed(root):
    db = ShardedDB(root, dim=8, shards=4, compact=True)
    db.put_many(
        KEYS,
        [[1 if index == offset else 0.0 for index in range(8)] for offset in range(10)],
        [{"n": offset} for offset in range(10)],
    )
    db.flush()
    return db


def test_sharded_count_bounds_and_filters(tmp_path):
    db = _seed(tmp_path / "shards")
    try:
        assert db.count() == 10
        assert db.count(prefix="doc-0000") == 1
        assert db.count(after="doc-0002", before="doc-0006") == 3
        assert db.count({"n": {"$gte": 7}}) == 3
        assert db.count({"n": {"$gte": 4}}, after="doc-0003", before="doc-0008") == 4
        assert db.count(prefix="doc-0000", after="doc-0000") == 0
    finally:
        db.close()


def test_sharded_count_survives_reopen_and_portable_load(tmp_path):
    root = tmp_path / "shards"
    db = _seed(root)
    db.close()

    reopened = ShardedDB(root, readonly=True)
    try:
        assert reopened.count() == 10
        assert reopened.count(after="doc-0007") == 2
    finally:
        reopened.close()

    portable = tmp_path / "portable"
    source = ShardedDB(root, readonly=True)
    try:
        source.export_portable(portable)
    finally:
        source.close()

    loaded = ShardedDB.load_portable(portable)
    try:
        assert loaded.count() == 10
        assert loaded.count({"n": {"$lt": 2}}, prefix="doc-000") == 2
    finally:
        loaded.close()


def test_sharded_count_validates_bounds(tmp_path):
    db = _seed(tmp_path / "shards")
    try:
        with pytest.raises(ValueError):
            db.count(prefix=1)
        with pytest.raises(ValueError):
            db.count(after=1)
        with pytest.raises(ValueError):
            db.count(before=1)
    finally:
        db.close()
