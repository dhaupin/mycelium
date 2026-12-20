"""T274: high-recall codecs end to end with the recommended E8 indexes."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.store import native
from mycelium.store.e8_index import E8IVFPQIndex, E8PQIndex
from mycelium.store.sharding import ShardedDB

CODECS = [
    ("packed-residual-e8-hp", "e8-hp"),
    ("packed-residual-e8-e8", "e8-e8"),
]
INDEXES = ["e8pq", "e8ivf"]
CASES = [
    (codec, kernel, index)
    for codec, kernel in CODECS
    for index in INDEXES
]
INDEX_TYPES = {"e8pq": E8PQIndex, "e8ivf": E8IVFPQIndex}


def _options(index: str) -> dict:
    if index == "e8ivf":
        return {"nlist": 8, "nprobe": 4, "candidates": 120}
    return {"candidates": 120}


def _corpus(count: int = 320, dim: int = 64, seed: int = 17, clusters: int = 8):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(clusters, dim)).astype(np.float32)
    labels = rng.integers(0, clusters, size=count)
    data = (
        centers[labels] + 0.35 * rng.normal(size=(count, dim))
    ).astype(np.float32)
    queries = (
        data[:24] + 0.15 * rng.normal(size=(24, dim))
    ).astype(np.float32)
    keys = [f"k{index:04d}" for index in range(count)]
    return data, queries, keys


def _exact_keys(vectors, keys, query, k: int = 10) -> list[str]:
    distances = ((vectors - query) ** 2).sum(axis=1)
    order = np.argsort(distances, kind="stable")[:k]
    return [keys[int(index)] for index in order]


def _targets(vectors, keys, queries, k: int = 10) -> list[list[str]]:
    return [_exact_keys(vectors, keys, query, k) for query in queries]


def _recall(rows, targets) -> float:
    hits = sum(
        len({match.key for match in row} & set(target))
        for row, target in zip(rows, targets)
    )
    total = sum(len(target) for target in targets)
    return hits / total if total else 0.0


def _lane_id(kernel: str) -> str:
    return f"{kernel}.v1.d64.b8.q6.r10"


def _assert_index(index_name: str, value) -> None:
    assert isinstance(value, INDEX_TYPES[index_name])


@pytest.mark.parametrize("codec,kernel,index", CASES)
def test_high_recall_codec_with_recommended_e8_index_end_to_end(
    tmp_path, codec, kernel, index
):
    data, queries, keys = _corpus()
    targets = _targets(data, keys, queries)
    payloads = [{"i": number} for number in range(len(keys))]
    path = tmp_path / "db.myc"
    options = _options(index)

    extra_key = "z-extra"
    extra = data[0].copy()
    deleted_key = keys[0]
    kept = [position for position in range(len(keys)) if keys[position] != deleted_key]
    after_vectors = np.vstack([data[kept], extra])
    after_keys = [keys[position] for position in kept] + [extra_key]
    after_targets = _targets(after_vectors, after_keys, queries)

    with MyceliumDB.open(
        path,
        dim=64,
        compact=True,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
        index=index,
        fsync=False,
        **options,
    ) as db:
        # Write through both single and bulk paths, then flush the snapshot.
        db.put(keys[0], data[0], payloads[0])
        db.put_many(keys[1:], data[1:], payloads[1:])
        db.flush()
        assert db.lane["lane_id"] == _lane_id(kernel)
        assert db.store.compact_codec == codec
        assert db.store.residual_bits == 10
        assert db.store.index_name == index
        assert db.stats()["index_ready"] is False

        warm = db.warm_index()
        assert warm["built"] is True
        assert warm["persisted"] is True
        assert db.stats()["index_ready"] is True
        with np.load(path) as archive:
            assert any(name.startswith("idx_") for name in archive.files)

        # Search the rerank vectors and the decoded codes themselves.
        single = db.search(queries[0], k=10)
        vector_hits = db.search_batch(queries, k=10)
        code_hits = db.search_batch(queries, k=10, source="codes")
        assert len(single) == 10
        assert single[0].key == keys[0]
        assert all(len(row) == 10 for row in vector_hits + code_hits)
        assert _recall(vector_hits, targets) >= 0.95
        assert _recall(code_hits, targets) >= 0.95
        assert db.scanned == "vectors"

        built = db.store._index
        _assert_index(index, built)
        db.search(queries[0], k=10)
        if index == "e8ivf":
            assert built.last_scanned < len(keys)
        else:
            assert built.last_scanned == len(keys)

        # Mutation makes the index stale; compaction flushes it out of the
        # snapshot and the next search rebuilds it for the new corpus.
        db.put(extra_key, extra, {"i": -1})
        db.delete(deleted_key)
        compacted = db.compact()
        assert compacted["compacted"] is True
        assert compacted["wal_bytes"] > 0
        assert compacted["count"] == len(keys)
        assert compacted["snapshot_bytes"] > 0
        assert db.search(extra, k=1)[0].key == extra_key
        post_compact = db.search_batch(queries, k=10)
        assert _recall(post_compact, after_targets) >= 0.95

    # Reopen must load the persisted index and answer both query sources.
    with MyceliumDB.open(path, dim=64, readonly=True) as reopened:
        assert reopened.store.compact_codec == codec
        assert reopened.store.index_name == index
        _assert_index(index, reopened.store._index)
        assert reopened.store._dirty is False
        assert reopened.stats()["index_ready"] is True
        assert reopened.scanned == "vectors"

        assert reopened.search(extra, k=1)[0].key == extra_key
        reopened_hits = reopened.search_batch(queries, k=10)
        reopened_codes = reopened.search_batch(queries, k=10, source="codes")
        assert all(len(row) == 10 for row in reopened_hits + reopened_codes)
        assert _recall(reopened_hits, after_targets) >= 0.95
        assert _recall(reopened_codes, after_targets) >= 0.95
        if index == "e8ivf":
            reopened.search(queries[0], k=10)
            assert reopened.store._index.last_scanned < len(reopened)


@pytest.mark.parametrize("index", INDEXES)
def test_single_put_after_warming_an_empty_store(tmp_path, index):
    path = tmp_path / "db.myc"
    vector = np.linspace(-1.0, 1.0, 64, dtype=np.float32)
    options = (
        {"nlist": 1, "nprobe": 1, "candidates": 10}
        if index == "e8ivf"
        else {"candidates": 10}
    )
    with MyceliumDB.open(
        path,
        dim=64,
        compact=True,
        compact_codec="packed-residual-e8-hp",
        compact_bits=6,
        residual_bits=10,
        index=index,
        fsync=False,
        **options,
    ) as db:
        assert db.warm_index()["built"] is True
        db.put("only", vector)
        db.flush()
        assert db.search(vector, k=1)[0].key == "only"
        assert db.warm_index()["built"] is True


@pytest.mark.parametrize("codec,kernel,index", CASES)
def test_compaction_drops_stale_index_and_reopen_rebuilds_it(
    tmp_path, codec, kernel, index
):
    data, queries, keys = _corpus(count=128, dim=64, seed=23)
    path = tmp_path / "db.myc"
    options = _options(index)
    extra = data[0].copy()

    with MyceliumDB.open(
        path,
        dim=64,
        compact=True,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
        index=index,
        fsync=False,
        **options,
    ) as db:
        db.put_many(keys, data)
        db.flush()
        db.warm_index()
        db.delete(keys[0])
        db.put("z-extra", extra, {"extra": True})
        compacted = db.compact()
        assert compacted["compacted"] is True
        # The compacted snapshot has no stale index arrays; closing without a
        # search keeps it that way.
        with np.load(path) as archive:
            assert not [name for name in archive.files if name.startswith("idx_")]

    with MyceliumDB.open(path, dim=64, readonly=True) as reopened:
        assert reopened.store.index_name == index
        _assert_index(index, reopened.store._index)
        assert reopened.stats()["index_ready"] is False
        assert reopened.search(extra, k=1)[0].key == "z-extra"
        assert reopened.stats()["index_ready"] is True
        assert len(reopened.search_batch(queries[:6], k=10)) == 6
        assert len(reopened.search(queries[0], k=10, source="codes")) == 10

    with MyceliumDB.open(path, warm_index=True) as writer:
        assert writer.stats()["index_ready"] is True
        assert writer.store.index_name == index
    with np.load(path) as archive:
        assert any(name.startswith("idx_") for name in archive.files)


@pytest.mark.skipif(
    not native.supports_i8_subset(), reason="native int8 subset scan not built"
)
@pytest.mark.parametrize("codec,kernel", CODECS)
def test_e8ivf_persists_q8_scan_for_high_recall_codecs(tmp_path, codec, kernel):
    data, queries, keys = _corpus(count=4200, dim=16, seed=31)
    targets = _targets(data, keys, queries)
    path = tmp_path / "db.myc"
    options = {"nlist": 8, "nprobe": 4, "candidates": 200}
    with MyceliumDB.open(
        path,
        dim=16,
        compact=True,
        compact_codec=codec,
        compact_bits=6,
        residual_bits=10,
        index="e8ivf",
        fsync=False,
        **options,
    ) as db:
        db.put_many(keys, data)
        db.flush()
        db.warm_index()
        index = db.store._index
        assert isinstance(index, E8IVFPQIndex)
        assert index._decoded_q8 is not None
        assert index._decoded_chunks == []
        with np.load(path) as archive:
            assert "idx_q8" in archive.files
            assert "idx_q8_scale" in archive.files
        hits = db.search_batch(queries, k=10)
        assert _recall(hits, targets) >= 0.95

    with MyceliumDB.open(path, dim=16, readonly=True) as reopened:
        assert reopened.stats()["index_ready"] is True
        index = reopened.store._index
        assert isinstance(index, E8IVFPQIndex)
        assert index._decoded_q8 is not None
        assert index._decoded_chunks == []
        assert reopened.search(data[0], k=1)[0].key == keys[0]
        hits = reopened.search_batch(queries, k=10)
        assert all(len(row) == 10 for row in hits)
        assert _recall(hits, targets) >= 0.95


@pytest.mark.parametrize("codec,kernel,index", CASES)
def test_recommended_e8_indexes_work_with_shards_and_portable_shards(
    tmp_path, codec, kernel, index
):
    data, queries, keys = _corpus(count=384, dim=64, seed=41)
    targets = _targets(data, keys, queries)
    options = _options(index)
    storage = {
        "compact": True,
        "compact_codec": codec,
        "compact_bits": 6,
        "residual_bits": 10,
        **options,
    }
    root = tmp_path / "shards"
    with ShardedDB(root, dim=64, shards=3, index=index, **storage) as db:
        db.put_many(keys, data)
        db.flush()
        assert db.stats()["distribution"] == [len(shard) for shard in db.shards]
        assert [shard.index_name for shard in db.shards] == [index] * 3
        hits = db.search_batch(queries, k=10)
        assert _recall(hits, targets) >= 0.95
        assert all(len(row) == 10 for row in hits)
        assert db.search(data[0], k=1)[0].key == keys[0]
        assert all(shard._dirty is False for shard in db.shards)
        assert all(isinstance(shard._index, INDEX_TYPES[index]) for shard in db.shards)
        db.flush()

    with ShardedDB(root, dim=64, readonly=True, **storage) as reopened:
        assert all(shard.index_name == index for shard in reopened.shards)
        assert all(
            isinstance(shard._index, INDEX_TYPES[index])
            and shard._dirty is False
            for shard in reopened.shards
        )
        hits = reopened.search_batch(queries, k=10)
        assert _recall(hits, targets) >= 0.95
        portable_dir = tmp_path / "portable"
        manifest = reopened.export_portable(portable_dir)
        assert manifest["lane"]["lane_id"] == _lane_id(kernel)
        assert manifest["storage"]["index"] == index
        assert all(
            entry["lane_id"] == _lane_id(kernel) for entry in manifest["shards"]
        )

    portable = ShardedDB.load_portable(portable_dir)
    try:
        assert portable.readonly
        assert [shard.index_name for shard in portable.shards] == [index] * 3
        assert all(
            isinstance(shard._index, INDEX_TYPES[index])
            for shard in portable.shards
        )
        assert portable.search(data[0], k=1)[0].key == keys[0]
        hits = portable.search_batch(queries, k=10)
        assert all(len(row) == 10 for row in hits)
        assert _recall(hits, targets) >= 0.95
        assert all(
            shard._dirty is False and isinstance(shard._index, INDEX_TYPES[index])
            for shard in portable.shards
        )
        batch = portable.search_batch(queries[:6], k=10, batch_queries=True)
        assert len(batch) == 6 and all(len(row) == 10 for row in batch)
    finally:
        portable.close()
