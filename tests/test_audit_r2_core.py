"""Audit round 2: core DB/storage consistency and malformed-input edges."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.ann import IvfIndex
from mycelium.backup import BackupStore
from mycelium.branches import BranchStore
from mycelium.changefeed import ChangeFeed
from mycelium.collection import open_collection
from mycelium.filters import compile_where
from mycelium.store.ivf import D4IVFPQIndex
from mycelium.vector_shard import (
    VectorShardedDB,
    VectorShardedRemote,
    VectorShardSpec,
)


def _db(tmp_path, name="db.myc", **options):
    defaults = dict(
        dim=4, log=False, fsync=False, auto_flush=False, compact=False
    )
    defaults.update(options)
    return MyceliumDB.open(tmp_path / name, **defaults)


def _feed_db(tmp_path, name="feed-db.myc"):
    feed = ChangeFeed(tmp_path / "changes.jsonl", fsync=False)
    db = _db(tmp_path, name, change_log=feed)
    return db, feed


def test_change_feed_rejects_empty_keys_before_mutating(tmp_path):
    db, _feed = _feed_db(tmp_path)
    try:
        with pytest.raises(ValueError, match="non-empty string key"):
            db.put("", [1, 0, 0, 0], {"n": 1})
        assert "" not in db
        ctx = db.transaction()
        ctx.put("", [1, 0, 0, 0], {"n": 1})
        with pytest.raises(ValueError, match="non-empty string key"):
            ctx.commit()
        assert "" not in db
        ctx.rollback()
        with pytest.raises(ValueError, match="non-empty string key"):
            db.put_many(["ok", ""], [[1, 0, 0, 0], [0, 1, 0, 0]], [{"a": 1}, {"a": 2}])
        assert "ok" not in db
        with pytest.raises(ValueError, match="non-empty string key"):
            db.write_batch(
                [
                    {"op": "put", "key": "ok", "vector": [1, 0, 0, 0], "payload": {}},
                    {"op": "put", "key": "", "vector": [1, 0, 0, 0], "payload": {}},
                ]
            )
        assert "ok" not in db
        db.put("keep", [1, 0, 0, 0], {})
        with pytest.raises(ValueError, match="non-empty string key"):
            db.delete("")
        with pytest.raises(ValueError, match="non-empty string key"):
            db.delete_many(["keep", ""])
        assert "keep" in db
    finally:
        db.close()


def test_write_batch_without_vector_records_zero_vector_in_change_feed(tmp_path):
    db, feed = _feed_db(tmp_path)
    try:
        result = db.write_batch(
            [{"op": "put", "key": "k", "payload": {"a": 1}}]
        )
        assert result.written == 1
        assert "k" in db
        records = feed.read()
        assert len(records) == 1
        assert records[0]["key"] == "k"
        assert records[0]["vector"] == [0.0, 0.0, 0.0, 0.0]
    finally:
        db.close()


def test_change_feed_rejects_malformed_manifests_and_checkpoints(tmp_path):
    feed = ChangeFeed(tmp_path / "bad.jsonl", fsync=False, rotate_records=1)
    for index in range(3):
        feed.append(
            [{"op": "put", "key": f"k{index}", "vector": [1, 0, 0, 0], "payload": {}}]
        )
    manifest_path = tmp_path / "bad.jsonl.manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["segments"]) == 2
    manifest["segments"][0]["index"] = "not-an-int"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    for action in (feed.read, feed.stats):
        with pytest.raises(ValueError, match="segment index"):
            action()

    deep = tmp_path / "deep.jsonl"
    deep_manifest = tmp_path / "deep.jsonl.manifest.json"
    deep_manifest.write_text(
        '{"format":"x","x":' + "[" * 20000 + "]" * 20000 + "}",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        ChangeFeed(deep, fsync=False).read()

    checkpoints = tmp_path / "bad.jsonl.checkpoints"
    checkpoints.mkdir()
    (checkpoints / "c.json").write_bytes(b"\xff\xfe")
    with pytest.raises(ValueError, match="cannot read checkpoint"):
        feed.get_checkpoint("c")
    (checkpoints / "c.json").write_text("[" * 20000 + "]" * 20000, encoding="utf-8")
    with pytest.raises(ValueError, match="cannot read checkpoint"):
        feed.get_checkpoint("c")

    deep_line = tmp_path / "line.jsonl"
    deep_line.write_text("[" * 20000 + "]" * 20000 + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="nested too deeply"):
        list(ChangeFeed(deep_line, fsync=False)._iter_records(deep_line))


def test_backup_and_branch_manifests_reject_deep_and_non_utf8_json(tmp_path):
    backups = BackupStore(tmp_path / "backups-root")
    backup_dir = backups.root / "backups" / "b1"
    backup_dir.mkdir(parents=True)
    branches = BranchStore(tmp_path / "branches-root")
    branch_dir = branches.root / "branches" / "b1"
    branch_dir.mkdir(parents=True)
    for directory, reader in ((backup_dir, backups._read), (branch_dir, branches._read)):
        manifest = directory / ("backup.json" if directory is backup_dir else "branch.json")
        manifest.write_text("[" * 20000 + "]" * 20000, encoding="utf-8")
        with pytest.raises(ValueError, match="cannot read"):
            reader(directory)
        manifest.write_bytes(b"\xff\xfe")
        with pytest.raises(ValueError, match="cannot read"):
            reader(directory)

    head = branches.root / "HEAD"
    head.write_bytes(b"\xff\n")
    with pytest.raises(ValueError, match="HEAD is not valid UTF-8"):
        branches.head()


def test_collection_manifest_and_filter_reject_deep_nesting(tmp_path):
    root = tmp_path / "collection"
    root.mkdir()
    (root / "manifest.json").write_text(
        "[" * 20000 + "]" * 20000, encoding="utf-8"
    )
    with pytest.raises(ValueError, match="corrupt collection manifest"):
        open_collection(root)

    where = {}
    cursor = where
    for _ in range(2000):
        child = {}
        cursor["$and"] = [child]
        cursor = child
    with pytest.raises(ValueError, match="nested too deeply"):
        compile_where(where)


def test_restore_marker_deep_json_fails_as_runtime_error(tmp_path):
    target = tmp_path / "restore-db.myc"
    (tmp_path / ".restore-db.myc.restore").write_text(
        "[" * 20000 + "]" * 20000, encoding="utf-8"
    )
    with pytest.raises(RuntimeError, match="cannot recover interrupted restore"):
        MyceliumDB.open(target, dim=4)


def _vector_db(tmp_path, name="vdb", compact=False):
    records = [
        ("a", [0.0, 0.0], {"n": "a"}),
        ("b", [10.0, 10.0], {"n": "b"}),
    ]
    return VectorShardedDB.create(
        tmp_path / name, records, 2, dim=2, seed=1, compact=compact
    )


def test_vector_shard_put_preserves_old_record_on_bad_payload(tmp_path):
    db = _vector_db(tmp_path)
    try:
        assert db.spec.shard_for([0.0, 0.0]) != db.spec.shard_for([10.0, 10.0])
        with pytest.raises(TypeError):
            db.put("a", [10.0, 10.0], {"bad": object()})
        vector, payload = db.get("a")
        assert payload == {"n": "a"}
        assert np.array_equal(vector, np.array([0.0, 0.0]))
        assert db.put("a", [10.0, 10.0], {"n": "moved"}) is db
        vector, payload = db.get("a")
        assert payload == {"n": "moved"}
        assert np.array_equal(vector, np.array([10.0, 10.0]))
        assert sum("a" in shard for shard in db.shards) == 1
    finally:
        db.close()


def test_vector_shard_put_many_preserves_old_records_on_bad_payload(tmp_path):
    db = _vector_db(tmp_path)
    try:
        with pytest.raises(TypeError):
            db.put_many(
                ["a", "b"],
                [[10.0, 10.0], [10.0, 10.0]],
                [{"bad": object()}, {"n": "new-b"}],
            )
        assert db.get("a")[1] == {"n": "a"}
        assert db.get("b")[1] == {"n": "b"}
        db.put_many(
            ["a", "b"],
            [[10.0, 10.0], [10.0, 10.0]],
            [{"n": "new-a"}, {"n": "new-b"}],
        )
        assert db.get("a")[1] == {"n": "new-a"}
        assert db.get("b")[1] == {"n": "new-b"}
        assert sum("a" in shard for shard in db.shards) == 1
    finally:
        db.close()


def test_vector_shard_export_records_each_shards_real_codec(tmp_path):
    records = [
        ("a", [0.0, 0.0, 0.0, 1.0], {"n": 1}),
        ("b", [0.0, 0.0, 1.0, 0.0], {"n": 2}),
    ]
    db = VectorShardedDB.create(
        tmp_path / "vdb", records, 2, dim=4, seed=1, compact=True
    )
    try:
        output = tmp_path / "portable"
        manifest = db.export_portable(output, format="mycs4")
        actual = [shard.compact_codec for shard in db.shards]
        assert [entry["codec"] for entry in manifest["shards"]] == actual
        assert all(codec == "packed-d4" for codec in actual)
        remote = VectorShardedRemote.open(output)
        hits = remote.search([0.0, 0.0, 0.0, 1.0], k=2, nprobe=2)
        assert {hit.key for hit in hits} == {"a", "b"}
    finally:
        db.close()


def test_vector_shard_create_failure_cleans_up_new_root(tmp_path):
    root = tmp_path / "failed-vdb"
    with pytest.raises(TypeError):
        VectorShardedDB.create(
            root, [("a", [1.0, 0.0], {"bad": object()})], 1, dim=2
        )
    assert not root.exists()
    db = VectorShardedDB.create(
        root, [("a", [1.0, 0.0], {"ok": 1})], 1, dim=2
    )
    try:
        assert db.get("a")[1] == {"ok": 1}
    finally:
        db.close()


def test_vector_shard_remote_rejects_bad_manifests(tmp_path):
    records = [("a", [0.0, 0.0, 0.0, 1.0], {"n": 1})]
    db = VectorShardedDB.create(
        tmp_path / "vdb", records, 1, dim=4, seed=1, compact=True
    )
    output = tmp_path / "portable"
    db.export_portable(output, format="mycs4")
    db.close()
    manifest_path = output / "manifest.json"
    good = json.loads(manifest_path.read_text(encoding="utf-8"))

    bad = dict(good)
    bad["spec"] = []
    manifest_path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt vector shard manifest"):
        VectorShardedRemote.open(output)

    bad = dict(good)
    bad["version"] = True
    manifest_path.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="portable version"):
        VectorShardedRemote.open(output)

    manifest_path.write_text("[" * 20000 + "]" * 20000, encoding="utf-8")
    with pytest.raises(ValueError, match="corrupt vector shard manifest"):
        VectorShardedRemote.open(output)

    manifest_path.unlink()
    real = tmp_path / "real-manifest.json"
    real.write_text(json.dumps(good), encoding="utf-8")
    os.symlink(real, manifest_path)
    with pytest.raises(ValueError, match="symlinked vector shard manifest"):
        VectorShardedRemote.open(output)


def test_vector_shard_spec_from_dict_rejects_non_object_and_bool_fields():
    with pytest.raises(ValueError, match="must be an object"):
        VectorShardSpec.from_dict([])
    base = {
        "schema": "mycelium-vector-shard@1",
        "spec": 1,
        "dim": 2,
        "shards": 1,
        "metric": "l2",
        "seed": 0,
        "centroids": [[0.0, 0.0]],
    }
    assert VectorShardSpec.from_dict(base).dim == 2
    for field in ("dim", "shards", "seed", "spec"):
        broken = dict(base)
        broken[field] = True
        with pytest.raises(ValueError, match="must be an integer"):
            VectorShardSpec.from_dict(broken)
    broken = dict(base)
    broken["centroids"] = [[True, 0.0]]
    with pytest.raises(ValueError, match="non-numeric"):
        VectorShardSpec.from_dict(broken)


def test_cache_incr_does_not_overwrite_a_non_cache_record(tmp_path):
    from mycelium.cache import MyceliumCache

    db = _db(tmp_path, "cache-db.myc")
    try:
        db.put("user", [1.0, 2.0, 3.0, 4.0], {"name": "real data"})
        db.put("scalar", [1.0, 0.0, 0.0, 0.0], "hello")
        cache = MyceliumCache(db)
        with pytest.raises(ValueError, match="not a cache entry"):
            cache.incr("user", 5)
        with pytest.raises(ValueError, match="not a cache entry"):
            cache.incr("scalar", 5)
        vector, payload = db.get("user")
        assert payload == {"name": "real data"}
        assert np.array_equal(vector, np.array([1.0, 2.0, 3.0, 4.0]))
        assert db.get("scalar")[1] == "hello"
        assert cache.fetch("user") is None
        assert cache.set_nx("user", 1) is False
    finally:
        db.close()


def test_ivf_and_ann_reject_invalid_search_arguments():
    rng = np.random.default_rng(7)
    matrix = rng.normal(size=(32, 4))
    index = D4IVFPQIndex(4, nlist=4, nprobe=2, candidates=10)
    index.add(matrix)
    with pytest.raises(ValueError, match="k must be"):
        index.search(matrix[0], k=-1)
    with pytest.raises(ValueError, match="nprobe must be"):
        index.search(matrix[0], k=2, nprobe=0)
    with pytest.raises(ValueError, match="nprobe must be"):
        index.search(matrix[0], k=2, nprobe=-1)
    with pytest.raises(ValueError, match="nprobe must be"):
        index.search(matrix[0], k=2, nprobe="x")
    with pytest.raises(ValueError, match="candidates must be"):
        index.search(matrix[0], k=2, candidates=0)
    with pytest.raises(ValueError, match="nprobe must be"):
        index.search_batch(matrix[:2], k=2, nprobe=0)
    assert index.search(matrix[0], k=0)[0] == []
    assert index.search(matrix[0], k=2)[0]

    ann = IvfIndex(matrix, nlist=4, nprobe=2, seed=1)
    with pytest.raises(ValueError, match="k must be"):
        ann.search(matrix[0], k=-1)
    with pytest.raises(ValueError, match="nprobe must be"):
        ann.search(matrix[0], k=2, nprobe="x")
    assert ann.search(matrix[0], k=0) == []
