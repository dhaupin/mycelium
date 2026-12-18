from argparse import Namespace

import numpy as np
import pytest

from experiments import vector_shard_batch
from mycelium.vector_shard import (
    VectorShardSpec,
    VectorShardedDB,
    partition_records,
    train_vector_shards,
)


def _clustered(n=240, dim=8, seed=21):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(4, dim))
    labels = rng.integers(0, 4, size=n)
    return (centers[labels] + 0.2 * rng.normal(size=(n, dim))).astype(np.float32)


def test_route_batch_matches_route_loop():
    vectors = _clustered()
    queries = np.asarray(vectors[:12] + 0.01)
    for metric in ("l2", "cosine"):
        spec = train_vector_shards(vectors, 4, seed=5, metric=metric)
        distances = spec.distances_batch(queries)
        assert np.allclose(
            distances, np.vstack([spec.distances(query) for query in queries])
        )
        for nprobe in (None, 1, 2, 4):
            assert spec.route_batch(queries, nprobe=nprobe) == [
                spec.route(query, nprobe=nprobe) for query in queries
            ]
        assert spec.route_batch([], nprobe=1) == []
        with pytest.raises(ValueError, match="nprobe"):
            spec.route_batch(queries, nprobe=0)
        with pytest.raises(ValueError, match="nprobe"):
            spec.route_batch(queries, nprobe=True)
        with pytest.raises(ValueError, match="between 1 and 4"):
            spec.route_batch(queries, nprobe=5)
        with pytest.raises(ValueError, match="shape"):
            spec.route_batch([[0.0]], nprobe=1)
        bad = np.asarray(queries).copy()
        bad[0, 0] = np.nan
        with pytest.raises(ValueError, match="non-finite"):
            spec.route_batch(bad, nprobe=1)


def test_partition_records_matches_individual_routing():
    vectors = _clustered()
    spec = train_vector_shards(vectors, 4, seed=5)
    records = [
        (f"k{index}", vectors[index], {"index": index})
        for index in range(len(vectors))
    ]
    groups = partition_records(spec, records)
    expected = [[] for _ in range(4)]
    for record in records:
        expected[spec.shard_for(record[1])].append(record)
    assert [[record[0] for record in group] for group in groups] == [
        [record[0] for record in group] for group in expected
    ]
    assert partition_records(spec, []) == [[], [], [], []]
    with pytest.raises(ValueError, match="dimension"):
        partition_records(spec, [("bad", [0.0, 1.0], None)])


def test_partition_records_spans_chunk_boundary():
    vectors = _clustered()
    spec = train_vector_shards(vectors, 4, seed=5)
    records = [
        (f"k{index}", vectors[index % len(vectors)], {"index": index})
        for index in range(8_200)
    ]
    groups = partition_records(spec, records)
    expected = [[] for _ in range(4)]
    for record in records:
        expected[spec.shard_for(record[1])].append(record[0])
    assert [[record[0] for record in group] for group in groups] == expected
    assert sum(len(group) for group in groups) == 8_200


def test_large_offset_distances_routing_and_training_are_exact():
    offset = 1e8
    first = np.array([offset, 0.0, 0.0, 0.0])
    second = np.array([offset + 1e-5, 0.0, 0.0, 0.0])
    spec = VectorShardSpec(
        dim=4,
        shards=2,
        centroids=(tuple(first), tuple(second)),
        metric="l2",
        seed=0,
    )
    query = second.copy()
    distances = spec.distances(query)
    expected = np.array(
        [np.sum((query - np.asarray(center)) ** 2) for center in spec.centroids]
    )
    assert np.allclose(distances, expected, rtol=0.0, atol=1e-20)
    assert distances[1] < distances[0]
    assert spec.route(query, nprobe=1) == [1]
    assert spec.route_batch([query], nprobe=1) == [[1]]
    rng = np.random.default_rng(7)
    left = first + 1e-7 * rng.normal(size=(24, 4))
    right = second + 1e-7 * rng.normal(size=(24, 4))
    trained = train_vector_shards(np.vstack([left, right]), 2, seed=0)
    assert trained.shard_for(first) != trained.shard_for(second)
    records = [("left", left[0], None), ("right", right[0], None)]
    groups = partition_records(trained, records)
    assert [record[0] for record in groups[trained.shard_for(left[0])]] == [
        "left"
    ]
    assert [record[0] for record in groups[trained.shard_for(right[0])]] == [
        "right"
    ]


def test_vector_sharded_batch_search_matches_per_query(tmp_path):
    vectors = _clustered(240, 8, 3)
    records = [
        (f"k{index:03d}", vectors[index], {"index": index})
        for index in range(len(vectors))
    ]
    db = VectorShardedDB.create(
        tmp_path / "vdb", records, 4, dim=8, seed=9, index="flat"
    )
    try:
        queries = np.asarray(vectors[:10] + 0.01)
        per_query = [db.search(query, k=7, nprobe=2) for query in queries]
        batched = db.search_batch(queries, k=7, nprobe=2, batch_queries=True)
        fallback = db.search_batch(queries, k=7, nprobe=2)
        assert len(batched) == len(queries)
        for batch, single, default in zip(batched, per_query, fallback):
            assert [match.key for match in batch] == [
                match.key for match in single
            ]
            assert [match.key for match in default] == [
                match.key for match in single
            ]
            assert [match.shard for match in batch] == [
                match.shard for match in single
            ]
            assert [match.payload for match in batch] == [
                match.payload for match in single
            ]
            assert all(
                abs(a.distance - b.distance) < 1e-9
                for a, b in zip(batch, single)
            )
        repeated = db.search_batch(
            [queries[0], queries[0]], k=7, nprobe=2, batch_queries=True
        )
        assert [match.key for match in repeated[0]] == [
            match.key for match in repeated[1]
        ]
        assert db.search_batch([], k=7) == []
        assert db.search_batch(queries, k=0, batch_queries=True) == [
            [] for _ in queries
        ]
        assert db.search(queries[0], k=0, search_workers=0) == []
        assert db.search_batch(
            [queries[0]], k=0, search_workers=0, batch_queries=True
        ) == [[]]
        assert db.search_batch([queries[0]], k=0, search_workers=0) == [[]]
        assert db.search(queries[0], k=0, index_nprobe=0) == []
        assert db.search_batch(
            [queries[0]], k=0, index_nprobe=0, batch_queries=True
        ) == [[]]
        with pytest.raises(ValueError, match="batch_queries"):
            db.search_batch(queries, batch_queries=1)
        with pytest.raises(ValueError, match="search_workers"):
            db.search_batch(queries, search_workers=0)
        with pytest.raises(ValueError, match="non-negative"):
            db.search_batch(queries, k=-1)
        with pytest.raises(ValueError, match="shape"):
            db.search_batch([[0.0]], nprobe=1, batch_queries=True)
    finally:
        db.close()


def test_vector_sharded_batch_search_parallel_matches_sequential(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("mycelium.vector_shard._FANOUT_MIN_WORK", 0)
    vectors = _clustered()
    records = [
        (f"k{index:03d}", vectors[index], {"index": index})
        for index in range(len(vectors))
    ]
    db = VectorShardedDB.create(
        tmp_path / "vdb", records, 4, dim=8, seed=9, index="flat"
    )
    try:
        queries = np.asarray(vectors[:12] + 0.01)
        parallel = db.search_batch(
            queries,
            k=5,
            nprobe=3,
            search_workers=4,
            batch_queries=True,
        )
        sequential = db.search_batch(
            queries,
            k=5,
            nprobe=3,
            search_workers=1,
            batch_queries=True,
        )
        assert [[match.key for match in row] for row in parallel] == [
            [match.key for match in row] for row in sequential
        ]
        assert [[match.shard for match in row] for row in parallel] == [
            [match.shard for match in row] for row in sequential
        ]
    finally:
        db.close()


def test_vector_sharded_batch_search_forwards_index_nprobe(tmp_path):
    rng = np.random.default_rng(12)
    vectors = rng.normal(size=(400, 8)).astype(np.float32)
    records = [
        (f"k{index}", vectors[index], {"index": index})
        for index in range(len(vectors))
    ]
    db = VectorShardedDB.create(
        tmp_path / "vdb",
        records,
        1,
        dim=8,
        seed=12,
        index="ivf",
        nlist=4,
        nprobe=4,
    )
    try:
        queries = [vectors[0], vectors[1]]
        db.search_batch(queries, k=5, index_nprobe=1, batch_queries=True)
        narrow = db.shards[0]._index.last_scanned
        db.search_batch(queries, k=5, index_nprobe=4, batch_queries=True)
        wide = db.shards[0]._index.last_scanned
        assert wide > narrow
        with pytest.raises(ValueError, match="index_nprobe"):
            db.search_batch(
                queries, k=5, index_nprobe=0, batch_queries=True
            )
    finally:
        db.close()


def test_vector_shard_batch_receipt(tmp_path):
    args = Namespace(
        corpus="clustered",
        count=240,
        dim=8,
        shards=4,
        clusters=4,
        queries=8,
        k=5,
        seed=3,
        spec_seed=5,
        workers=[1, 2],
        nprobes=[2, 4],
        index="flat",
        nlist=None,
        index_nprobe=None,
        compact=False,
        warmup=True,
        root=tmp_path / "root",
    )
    receipt = vector_shard_batch.run(args)
    assert receipt["schema"] == "mycelium-vector-shard-batch@1"
    assert receipt["count"] == 240
    assert receipt["index"] == "flat"
    assert receipt["train_s"] >= 0
    assert receipt["build_s"] >= 0
    assert receipt["open_s"] >= 0
    assert len(receipt["results"]) == 4
    assert all(result["matches_identical"] for result in receipt["results"])
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])
    assert all(result["per_query_qps"] > 0 for result in receipt["results"])
    assert all(result["batch_qps"] > 0 for result in receipt["results"])
    assert all(result["batch_speedup"] > 0 for result in receipt["results"])
