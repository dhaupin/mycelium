"""MYCS4 shard export and vector-routed remote fanout."""

import json
import math

import numpy as np
import pytest

from mycelium.portable4 import FileRangeSource
from mycelium.remote import RemoteSnapshot
from mycelium.store.sharding import ShardedDB
from mycelium.vector_shard import VectorShardedDB, VectorShardedRemote


def _records(count=400, dim=8, seed=9):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    return vectors, [(f"k{index}", vectors[index], {"i": index}) for index in range(count)]


def _vector_db(tmp_path, compact=True):
    vectors, records = _records()
    root = tmp_path / "db"
    database = VectorShardedDB.create(
        root, records, 4, dim=8, seed=3, index="flat", compact=compact
    )
    return vectors, database, root


def test_vector_shard_mycs4_export_reads_only_probed_shards(tmp_path):
    vectors, database, _ = _vector_db(tmp_path)
    output = tmp_path / "portable"
    manifest = database.export_portable(output, format="mycs4")
    assert manifest["format"] == "mycs4"
    assert sorted(path.suffix for path in output.glob("shard-*")) == [".mycs4"] * 4

    remote = VectorShardedRemote.open(output)
    assert remote.stats()["count"] == 400
    query = vectors[17]
    expected = database.search(query, k=10, nprobe=1)
    found = remote.search(query, k=10, nprobe=1)
    assert [match.key for match in found] == [match.key for match in expected]
    assert remote.last_search["shards"] == [expected[0].shard]
    assert remote.last_search["bytes_read"] < remote.stats()["total_bytes"]
    assert remote.stats()["bytes_fraction"] < 1.0


def test_vector_remote_full_probe_matches_the_local_result(tmp_path):
    vectors, database, _ = _vector_db(tmp_path)
    output = tmp_path / "portable"
    database.export_portable(output, format="mycs4")
    remote = VectorShardedRemote.open(output)
    query = vectors[42]
    expected = database.search(query, k=10)
    found = remote.search(query, k=10, nprobe=4)
    assert [match.key for match in found] == [match.key for match in expected]
    assert remote.last_search["shards"] == [0, 1, 2, 3]


def test_vector_remote_rejects_a_tampered_spec(tmp_path):
    _, database, _ = _vector_db(tmp_path)
    output = tmp_path / "portable"
    database.export_portable(output, format="mycs4")
    manifest_path = output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["spec"]["seed"] += 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="spec hash"):
        VectorShardedRemote.open(output)


def test_vector_export_requires_compact_shards(tmp_path):
    _, database, _ = _vector_db(tmp_path, compact=False)
    with pytest.raises(ValueError, match="compact"):
        database.export_portable(tmp_path / "portable", format="mycs4")


def test_key_hash_shard_export_can_write_mycs4(tmp_path):
    vectors, records = _records()
    root = tmp_path / "keyed"
    database = ShardedDB(root, dim=8, shards=4, index="flat", compact=True)
    database.put_many(
        [key for key, _, _ in records],
        vectors,
        [payload for _, _, payload in records],
    )
    output = tmp_path / "portable"
    manifest = database.export_portable(output, format="mycs4")
    assert manifest["format"] == "mycs4"
    target = output / "shard-000.mycs4"
    snapshot = RemoteSnapshot(FileRangeSource(target))
    found = snapshot.search(vectors[0], k=3)
    assert found
    assert found[0][2] is not None


def test_remote_search_matches_a_local_mycs4_export(tmp_path):
    vectors, records = _records(count=120)
    from mycelium import MyceliumDB

    database = MyceliumDB(
        tmp_path / "db.myc",
        dim=8,
        compact=True,
        fsync=False,
        auto_flush=False,
    )
    database.put_many(
        [key for key, _, _ in records],
        vectors,
        [payload for _, _, payload in records],
    )
    database.flush()
    output = tmp_path / "snapshot.mycs4"
    database.export_portable(output, format="mycs4", timestamps=False)
    expected = database.search(vectors[0], k=5)
    snapshot = RemoteSnapshot(FileRangeSource(output))
    found = snapshot.search(vectors[0], k=5)
    assert [match[0] for match in found] == [match.key for match in expected]
    database.close()


def test_vector_fanout_receipt_small(tmp_path):
    from experiments.vector_fanout_receipt import run

    receipt = run(
        count=200,
        dim=8,
        queries=5,
        shards=4,
        seed=3,
        nprobe_values=(1, 4),
        root=str(tmp_path / "fanout"),
        out=str(tmp_path / "fanout.json"),
    )
    one, four = receipt["results"]
    assert four["nprobe"] == 4
    assert four["recall_at_10"] >= 0.9
    assert one["bytes_fraction"] < four["bytes_fraction"]


def test_load_portable_rejects_a_mycs4_shard_export(tmp_path):
    vectors, records = _records()
    database = ShardedDB(
        tmp_path / "keyed", dim=8, shards=4, index="flat", compact=True
    )
    database.put_many([key for key, _, _ in records], vectors)
    output = tmp_path / "portable"
    database.export_portable(output, format="mycs4")
    with pytest.raises(ValueError, match="range reader"):
        ShardedDB.load_portable(output)


def test_vector_remote_rejects_a_mycs3_export(tmp_path):
    _, database, _ = _vector_db(tmp_path)
    output = tmp_path / "portable"
    database.export_portable(output, format="mycs3")
    with pytest.raises(ValueError, match="MYCS4"):
        VectorShardedRemote.open(output)


def test_remote_search_chunks_match_the_whole_code_section(tmp_path):
    vectors, records = _records(count=120)
    from mycelium import MyceliumDB

    database = MyceliumDB(
        tmp_path / "db.myc", dim=8, compact=True, fsync=False, auto_flush=False
    )
    database.put_many([key for key, _, _ in records], vectors)
    database.flush()
    output = tmp_path / "snapshot.mycs4"
    database.export_portable(output, format="mycs4", timestamps=False)
    snapshot = RemoteSnapshot(FileRangeSource(output))
    whole = snapshot.search(vectors[3], k=5)
    snapshot.clear_cache()
    chunked = snapshot.search(vectors[3], k=5, chunk=7)
    # The ranking is the contract. Distance bits are not: the reader feeds a
    # different row count to BLAS per chunk, and kernel selection can round the
    # last bit differently.
    assert [hit[0] for hit in chunked] == [hit[0] for hit in whole]
    for chunked_hit, whole_hit in zip(chunked, whole):
        assert math.isclose(chunked_hit[1], whole_hit[1], rel_tol=1e-12, abs_tol=1e-12)
    database.close()
