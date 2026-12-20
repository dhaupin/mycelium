"""T260-API: unified collection filters, bounds, scans, and capabilities."""

from __future__ import annotations

import contextlib
import json

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.collection import (
    Collection,
    collection_capabilities,
    open_collection,
)
from mycelium.store.sharding import ShardedDB, ShardedSearch
from mycelium.vector_shard import VectorShardedDB

DIM = 8
COUNT = 48
WHERE_CASES = [
    {"group": 1},
    {"n": {"$gte": 18, "$lt": 40}},
    {"$or": [{"group": 0}, {"tag": "odd"}]},
    {"tag": {"$in": ["even"]}, "n": {"$lte": 25}},
    {"note": {"$exists": False}},
    {"note": {"$exists": True}},
    {"meta": {"bucket": 1}},
    {},
    {"group": 99},
]


def _dataset(n=COUNT, dim=DIM, seed=20261219):
    rng = np.random.default_rng(seed)
    keys = [f"doc-{index:03d}" for index in range(n)]
    vectors = rng.normal(size=(n, dim)).astype(np.float32)
    payloads = []
    for index in range(n):
        payload = {
            "group": index % 3,
            "n": index,
            "tag": "even" if index % 2 == 0 else "odd",
            "meta": {"bucket": index % 2},
        }
        if index % 4 == 0:
            payload["note"] = f"note-{index}"
        payloads.append(payload)
    return keys, vectors, payloads


def _records(keys, vectors, payloads):
    return [
        (key, vectors[index], payloads[index])
        for index, key in enumerate(keys)
    ]


@contextlib.contextmanager
def _collections(tmp_path, *, payload_index=False):
    keys, vectors, payloads = _dataset()
    local = MyceliumDB.open(
        tmp_path / "local.npz", dim=DIM, index="flat"
    )
    sharded = ShardedDB(
        tmp_path / "keyed", dim=DIM, shards=4, index="flat"
    )
    vector = VectorShardedDB.create(
        tmp_path / "vector",
        _records(keys, vectors, payloads),
        3,
        dim=DIM,
        seed=20261219,
        index="flat",
    )
    try:
        local.put_many(keys, vectors, payloads)
        local.flush()
        sharded.put_many(keys, vectors, payloads)
        sharded.flush()
        if payload_index:
            for shard in sharded.shards:
                shard.build_payload_index()
        yield local, sharded, vector, keys, vectors, payloads
    finally:
        local.close()
        sharded.close()
        vector.close()


def _assert_matches(actual, expected):
    assert [match.key for match in actual] == [match.key for match in expected]
    assert [match.payload for match in actual] == [
        match.payload for match in expected
    ]
    assert [match.distance for match in actual] == pytest.approx(
        [match.distance for match in expected], abs=1e-4
    )


def test_sharded_and_vector_filtered_search_match_local(tmp_path):
    with _collections(tmp_path) as (
        local,
        sharded,
        vector,
        keys,
        vectors,
        _payloads,
    ):
        queries = [vectors[0], vectors[11], vectors[31]]
        for where in WHERE_CASES:
            for query in queries:
                expected = local.search(query, k=5, where=where)
                _assert_matches(
                    sharded.search(query, k=5, where=where), expected
                )
                _assert_matches(
                    vector.search(query, k=5, where=where, nprobe=None),
                    expected,
                )
            expected_batch = local.search_batch(queries, k=5, where=where)
            sharded_batch = sharded.search_batch(
                queries, k=5, where=where, batch_queries=True
            )
            sharded_default = sharded.search_batch(queries, k=5, where=where)
            vector_batch = vector.search_batch(
                queries, k=5, where=where, nprobe=None, batch_queries=True
            )
            vector_default = vector.search_batch(
                queries, k=5, where=where, nprobe=None
            )
            for row, expected_row in zip(sharded_batch, expected_batch):
                _assert_matches(row, expected_row)
            for row, expected_row in zip(sharded_default, expected_batch):
                _assert_matches(row, expected_row)
            for row, expected_row in zip(vector_batch, expected_batch):
                _assert_matches(row, expected_row)
            for row, expected_row in zip(vector_default, expected_batch):
                _assert_matches(row, expected_row)


def test_filtered_sharded_search_parallel_matches_sequential(
    tmp_path, monkeypatch
):
    monkeypatch.setattr("mycelium.store.sharding._FANOUT_MIN_WORK", 0)
    monkeypatch.setattr("mycelium.vector_shard._FANOUT_MIN_WORK", 0)
    with _collections(tmp_path) as (
        _local,
        sharded,
        vector,
        _keys,
        vectors,
        _payloads,
    ):
        where = {"n": {"$gte": 10, "$lt": 35}}
        query = vectors[4]
        expected = sharded.search(query, k=6, where=where, search_workers=1)
        parallel = sharded.search(query, k=6, where=where, search_workers=4)
        _assert_matches(parallel, expected)
        batch_expected = sharded.search_batch(
            vectors[:4], k=6, where=where, search_workers=1, batch_queries=True
        )
        batch_parallel = sharded.search_batch(
            vectors[:4], k=6, where=where, search_workers=4, batch_queries=True
        )
        for row, expected_row in zip(batch_parallel, batch_expected):
            _assert_matches(row, expected_row)
        vector_expected = vector.search(
            query, k=6, where=where, nprobe=None, search_workers=1
        )
        vector_parallel = vector.search(
            query, k=6, where=where, nprobe=None, search_workers=4
        )
        _assert_matches(vector_parallel, vector_expected)
        vector_batch = vector.search_batch(
            vectors[:4],
            k=6,
            where=where,
            nprobe=None,
            search_workers=4,
            batch_queries=True,
        )
        for row, expected_row in zip(
            vector_batch,
            [
                vector.search(
                    item, k=6, where=where, nprobe=None, search_workers=1
                )
                for item in vectors[:4]
            ],
        ):
            _assert_matches(row, expected_row)


def test_sharded_filtered_search_with_loaded_payload_index(tmp_path):
    with _collections(tmp_path, payload_index=True) as (
        local,
        sharded,
        vector,
        _keys,
        vectors,
        _payloads,
    ):
        for where in WHERE_CASES:
            query = vectors[7]
            expected = local.search(query, k=7, where=where)
            _assert_matches(
                sharded.search(query, k=7, where=where), expected
            )
            _assert_matches(
                vector.search(query, k=7, where=where, nprobe=None), expected
            )


def test_sharded_count_bounds_and_filters_match_local(tmp_path):
    with _collections(tmp_path, payload_index=True) as (
        local,
        sharded,
        vector,
        _keys,
        _vectors,
        _payloads,
    ):
        cases = [
            (None, {}),
            ({"group": 1}, {}),
            ({"n": {"$gte": 20}}, {}),
            ({"meta": {"bucket": 1}}, {"prefix": "doc-0"}),
            ({"tag": "odd"}, {"after": "doc-005", "before": "doc-040"}),
            ({"group": 2}, {"start": "doc-010", "end": "doc-035"}),
            (
                {"$or": [{"group": 0}, {"tag": "even"}]},
                {"prefix": "doc-", "after": "doc-008", "before": "doc-030"},
            ),
            (None, {"start": "doc-020", "end": "doc-025"}),
            ({"group": 99}, {"prefix": "doc-"}),
        ]
        for where, bounds in cases:
            expected = local.count(where, **bounds)
            assert sharded.count(where, **bounds) == expected
            assert vector.count(where, **bounds) == expected
        for bad in (
            {"prefix": 1},
            {"after": 1},
            {"before": 1},
            {"start": 1},
            {"end": 1},
        ):
            with pytest.raises(ValueError, match="string or None"):
                sharded.count(**bad)
            with pytest.raises(ValueError, match="string or None"):
                vector.count(**bad)
            with pytest.raises(ValueError, match="string or None"):
                sharded.scan(**bad)
            with pytest.raises(ValueError, match="string or None"):
                vector.scan(**bad)
        with pytest.raises(ValueError, match="limit"):
            sharded.scan(limit=0)
        with pytest.raises(ValueError, match="limit"):
            sharded.scan(limit=True)
        with pytest.raises(ValueError, match="limit"):
            vector.scan(limit=0)


def _scan_pages_equal(actual, expected, *, compare_vectors=False):
    assert [item.key for item in actual.items] == [
        item.key for item in expected.items
    ]
    assert [item.payload for item in actual.items] == [
        item.payload for item in expected.items
    ]
    assert actual.next_after == expected.next_after
    assert actual.has_more == expected.has_more
    if compare_vectors:
        assert [item.vector is None for item in actual.items] == [
            item.vector is None for item in expected.items
        ]
        for left, right in zip(actual.items, expected.items):
            if left.vector is not None:
                assert np.allclose(left.vector, right.vector, atol=1e-6)


def test_sharded_and_vector_scan_match_local(tmp_path):
    with _collections(tmp_path) as (
        local,
        sharded,
        vector,
        _keys,
        _vectors,
        _payloads,
    ):
        cases = [
            {"prefix": "doc-", "limit": 7},
            {"where": {"group": 1}, "limit": 5},
            {"reverse": True, "limit": 6},
            {"after": "doc-010", "before": "doc-030", "limit": 4},
            {"start": "doc-020", "end": "doc-035", "limit": 8},
            {"reverse": True, "after": "doc-030", "limit": 5},
            {
                "where": {"note": {"$exists": True}},
                "limit": 3,
                "include_vectors": True,
            },
            {"where": {"group": 99}, "limit": 3},
        ]
        for kwargs in cases:
            expected = local.scan(**kwargs)
            _scan_pages_equal(
                sharded.scan(**kwargs),
                expected,
                compare_vectors=kwargs.get("include_vectors", False),
            )
            _scan_pages_equal(
                vector.scan(**kwargs),
                expected,
                compare_vectors=kwargs.get("include_vectors", False),
            )


def test_compact_portable_and_bounded_sharded_search_filters(tmp_path):
    keys, vectors, payloads = _dataset()
    root = tmp_path / "compact"
    db = ShardedDB(
        root, dim=DIM, shards=4, index="flat", compact=True
    )
    db.put_many(keys, vectors, payloads)
    db.flush()
    db.close()

    bounded = ShardedSearch(root, resident_shards=1, search_workers=2)
    expected_handle = ShardedDB(root, readonly=True)
    try:
        queries = [vectors[0], vectors[15]]
        for where in ({"group": 1}, {"meta": {"bucket": 0}}):
            expected = expected_handle.search_batch(
                queries, k=5, where=where
            )
            for row, expected_row in zip(
                bounded.search_batch(queries, k=5, where=where),
                expected,
            ):
                _assert_matches(row, expected_row)
            for row, expected_row in zip(
                bounded.search_batch(
                    queries, k=5, where=where, batch_queries=True
                ),
                expected,
            ):
                _assert_matches(row, expected_row)
            query = queries[0]
            _assert_matches(
                bounded.search(query, k=5, where=where),
                expected_handle.search(query, k=5, where=where),
            )
    finally:
        bounded.close()
        expected_handle.close()

    portable_dir = tmp_path / "portable"
    source = ShardedDB(root, readonly=True)
    try:
        source.export_portable(portable_dir)
    finally:
        source.close()
    portable = open_collection(portable_dir)
    try:
        assert portable.count({"group": 1}) == 16
        # The last loop case used meta.bucket=0; check a known group filter
        # against the full sharded reference handle for the same compact data.
        reference = ShardedDB(root, readonly=True)
        try:
            expected = reference.search(
                vectors[0], k=5, where={"group": 1}
            )
        finally:
            reference.close()
        actual = portable.search(vectors[0], k=5, where={"group": 1})
        _assert_matches(actual, expected)
        expected_keys = [
            key
            for key, payload in zip(keys, payloads)
            if payload["group"] == 1
        ]
        page = portable.scan(where={"group": 1}, limit=5)
        assert [item.key for item in page.items] == expected_keys[:5]
        assert page.has_more is True
        assert page.next_after == expected_keys[4]
    finally:
        portable.close()



def test_collection_capabilities_are_json_safe(tmp_path):
    with _collections(tmp_path) as (
        local,
        sharded,
        vector,
        _keys,
        _vectors,
        _payloads,
    ):
        for handle, kind in (
            (local, "local"),
            (sharded, "key_sharded"),
            (vector, "vector_sharded"),
        ):
            assert isinstance(handle, Collection)
            caps = collection_capabilities(handle)
            assert caps["kind"] == kind
            assert caps["dim"] == DIM
            assert caps["count"] == COUNT
            assert caps["writable"] is True
            assert caps["supports"]["filters"] is True
            if kind == "vector_sharded":
                assert caps["metric"] == "l2"
            json.dumps(caps, allow_nan=False, sort_keys=True)
        sharded_caps = collection_capabilities(sharded)
        assert sharded_caps["shards"] == 4
        vector_caps = collection_capabilities(vector)
        assert vector_caps["shards"] == 3
        sharded.close()
        bounded = ShardedSearch(tmp_path / "keyed", resident_shards=1)
        try:
            caps = collection_capabilities(bounded)
            assert caps["kind"] == "key_sharded_search"
            assert caps["writable"] is False
            assert caps["supports"]["filters"] is True
            assert caps["supports"]["scan"] is False
            json.dumps(caps, allow_nan=False)
        finally:
            bounded.close()


def test_open_collection_detects_local_sharded_vector_and_portable(tmp_path):
    with _collections(tmp_path) as (
        local,
        sharded,
        vector,
        keys,
        vectors,
        payloads,
    ):
        local_path = tmp_path / "local.npz"
        sharded_root = tmp_path / "keyed"
        vector_root = tmp_path / "vector"
        portable_db_path = tmp_path / "portable-source.myc"
        compact = MyceliumDB.open(
            portable_db_path, dim=DIM, index="flat", compact=True
        )
        try:
            compact.put_many(keys, vectors, payloads)
            compact.flush()
            portable_path = tmp_path / "source.mycs"
            compact.export_portable(portable_path)
        finally:
            compact.close()

    local = open_collection(local_path, readonly=True)
    try:
        assert isinstance(local, Collection)
        assert local.search(vectors[0], k=3, where={"group": 1})
        assert collection_capabilities(local)["readonly"] is True
    finally:
        local.close()

    sharded = open_collection(sharded_root, readonly=True)
    try:
        assert isinstance(sharded, ShardedDB)
        assert sharded.count({"group": 1}) == 16
        assert sharded.scan(where={"group": 1}, limit=2).has_more
    finally:
        sharded.close()

    vector = open_collection(vector_root, readonly=True)
    try:
        assert isinstance(vector, VectorShardedDB)
        assert vector.search(vectors[1], k=4, where={"group": 1}, nprobe=None)
        assert vector.count({"group": 1}) == 16
    finally:
        vector.close()

    portable = open_collection(portable_path)
    try:
        assert isinstance(portable, Collection)
        caps = collection_capabilities(portable)
        assert caps["kind"] == "portable"
        assert caps["writable"] is False
        assert portable.search(vectors[0], k=3, where={"group": 1})
    finally:
        portable.close()

    # A missing path creates a local database when dim is supplied.
    new_path = tmp_path / "new" / "db.npz"
    created = open_collection(new_path, dim=DIM)
    try:
        created.put("k", [0.0] * DIM, {"group": 0})
        assert created.get("k")[1] == {"group": 0}
    finally:
        created.close()

    with pytest.raises(ValueError, match="readonly"):
        open_collection(local_path, readonly="yes")
    unknown = tmp_path / "unknown"
    unknown.mkdir()
    with pytest.raises(ValueError, match="manifest"):
        open_collection(unknown)
    (unknown / "manifest.json").write_text(
        json.dumps({"schema": "other@1"}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="unknown collection manifest"):
        open_collection(unknown)
