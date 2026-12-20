"""T261-PERF: parity tests for 0.4.0 hot-path primitives."""

from __future__ import annotations

import base64

import numpy as np
import pytest

from mycelium.payload_index import PayloadIndex, candidate_keys
from mycelium.store import D4IVFPQIndex, E8IVFPQIndex, l2
from mycelium.store import wal as wal_module
from mycelium.store.wal import decode_record, encode_record, read_records


def _payloads():
    return [
        {"n": 2, "s": "b", "flag": True, "same": 1},
        {"n": 10, "s": "a", "flag": False, "same": 1.0},
        {"n": -1, "s": "c", "flag": True, "same": "1"},
        {"n": 2.5, "s": "aa", "flag": False},
        {"n": 0, "s": "b", "flag": True, "same": None},
        {"n": 7, "s": "z", "flag": False, "same": 2},
    ]


def _queries(index):
    return [
        {"n": 2},
        {"n": 2.0},
        {"n": {"$gte": 0}},
        {"n": {"$lt": 2.5}},
        {"s": "b"},
        {"s": {"$gte": "b"}},
        {"flag": True},
        {"flag": {"$ne": True}},
        {"same": 1},
        {"same": {"$exists": False}},
        {"$and": [{"n": {"$gte": 0}}, {"flag": True}]},
        {"$or": [{"s": "a"}, {"n": {"$gt": 5}}]},
        {"$and": [{"n": {"$in": [2, 10]}}, {"s": {"$in": ["a", "b"]}}]},
    ]


def test_payload_index_add_many_matches_sequential_adds():
    old_keys = ["old0", "old1"]
    old_payloads = [{"n": 5, "s": "m"}, {"n": -3, "s": "a"}]
    new_keys = [f"k{i}" for i in range(12)]
    new_payloads = _payloads() + _payloads()
    incremental = PayloadIndex(old_keys, old_payloads)
    sequential = PayloadIndex(old_keys, old_payloads)
    incremental.add_many(new_keys, new_payloads)
    for key, payload in zip(new_keys, new_payloads):
        sequential.add(key, payload)
    assert incremental.stats() == sequential.stats()
    assert incremental._ordered == sequential._ordered
    assert incremental._exists == sequential._exists
    for where in _queries(incremental):
        assert candidate_keys(where, incremental) == candidate_keys(where, sequential)


def test_payload_index_add_many_empty_and_atomic_validation():
    index = PayloadIndex(["a"], [{"n": 1}])
    before = (index.stats(), {k: list(v) for k, v in index._ordered.items()})
    index.add_many([], [])
    assert index.stats() == before[0]
    with pytest.raises(ValueError):
        index.add_many(["b", "a"], [{"n": 2}, {"n": 3}])
    assert index.stats() == before[0]
    assert "b" not in index.all_keys
    with pytest.raises(ValueError):
        index.add_many(["b", "b"], [{"n": 2}, {"n": 2}])
    assert "b" not in index.all_keys
    with pytest.raises(TypeError):
        index.add_many([1], [{"n": 2}])
    assert index.stats() == before[0]


def test_payload_index_add_many_then_replace_and_remove_match_rebuild():
    keys = [f"k{i}" for i in range(len(_payloads()))]
    index = PayloadIndex([], [])
    index.add_many(keys, _payloads())
    index.replace("k1", _payloads()[1], {"n": 3, "s": "bb", "flag": True})
    index.remove("k4", _payloads()[4])
    rebuilt = PayloadIndex(
        [key for key in keys if key != "k4"],
        [
            {"n": 3, "s": "bb", "flag": True} if key == "k1" else payload
            for key, payload in zip(keys, _payloads())
            if key != "k4"
        ],
    )
    assert index.stats() == rebuilt.stats()
    assert index._ordered == rebuilt._ordered
    for where in _queries(index):
        assert candidate_keys(where, index) == candidate_keys(where, rebuilt)


def test_l2_subset_norms_matches_gather_and_ties(monkeypatch):
    monkeypatch.setattr(l2._native, "nearest_l2_subset", lambda *args: None)
    monkeypatch.setattr(l2._native, "nearest_l2", lambda *args: None)
    rng = np.random.default_rng(17)
    matrix = rng.normal(size=(900, 6)).astype(np.float32)
    matrix[500:520] = matrix[700:720]
    ids = np.array([0, 7, 100, 500, 501, 600, 700, 701, 899], dtype=np.int64)
    norms = np.einsum("ij,ij->i", matrix, matrix)
    for query in (matrix[500], rng.normal(size=6).astype(np.float32)):
        expected = l2.nearest_arrays(matrix[ids], query, 5)
        found = l2.nearest_subset_arrays(matrix, ids, query, 5, norms=norms)
        assert found[0].tolist() == expected[0].tolist()
        assert np.array_equal(found[1], expected[1])
        plain = l2.nearest_subset(matrix, ids, query, 5, norms=norms)
        assert plain == l2.nearest_subset(matrix, ids, query, 5)


def _ivf_fixture(cls, seed=31):
    rng = np.random.default_rng(seed)
    centers = rng.normal(size=(6, 8)) * 6.0
    blocks = [center + rng.normal(scale=0.4, size=(340, 8)) for center in centers]
    data = np.vstack(blocks)
    index = cls(8, nlist=6, nprobe=2, candidates=120, affine=True)
    if cls is E8IVFPQIndex:
        index = cls(
            8,
            nlist=6,
            nprobe=2,
            candidates=120,
            adaptive_nprobe=4.0,
            adaptive_extra=1,
            affine=True,
        )
    index.fit(data).add(data)
    queries = np.vstack([data[3], data[340 + 4], data[680 + 5], data[1020 + 6]])
    return index, queries


@pytest.mark.parametrize("cls", [D4IVFPQIndex, E8IVFPQIndex])
def test_ivf_search_batch_matches_per_query_including_shared_ranges(cls):
    index, queries = _ivf_fixture(cls)
    batch = index.search_batch(queries, k=9)
    single = [index.search(query, k=9) for query in queries]
    assert batch == single
    explicit = index.search_batch(queries, k=5, nprobe=3, candidates=60)
    assert explicit == [index.search(query, k=5, nprobe=3, candidates=60) for query in queries]


def test_ivf_search_batch_handles_empty_and_empty_cells():
    index, queries = _ivf_fixture(D4IVFPQIndex)
    assert index.search_batch([], k=3) == []
    # A cell selection with no rows is impossible for fitted data, but an
    # empty index keeps the same empty-result contract as search().
    empty = D4IVFPQIndex(8, nlist=2, nprobe=1)
    empty.fit(np.zeros((4, 8)) + np.arange(4)[:, None])
    assert empty.search_batch(queries[:2], k=3) == [([], []), ([], [])]
    # Empty query ranges are also returned directly by the grouped path.
    assert index.search_batch([queries[0]], k=3) == [index.search(queries[0], k=3)]


def test_wal_raw_codes_option_preserves_default_and_bytes():
    records = [
        {"op": "put_code", "key": "a", "code": b"\x00\x01\xff", "payload": {"i": 1}},
        {
            "op": "put_many_code",
            "items": [
                {"key": "b", "code": b"abc", "payload": None},
                {"key": "c", "code": b"def", "payload": {"x": [1, True]}},
            ],
        },
        {
            "op": "batch",
            "items": [
                {"op": "put_code", "key": "d", "code": b"ghi", "payload": {}},
                {"op": "delete", "key": "a"},
                {"op": "put", "key": "e", "vector": [1.0, 2.0], "payload": None},
            ],
        },
    ]
    for record in records:
        frame = encode_record(record)
        body = frame[8:]
        default = decode_record(body)
        raw = decode_record(body, raw_codes=True)
        assert encode_record(default) == frame
        assert encode_record(raw) == frame
        if record["op"] == "put_code":
            assert default["code"] == base64.b64encode(b"\x00\x01\xff").decode("ascii")
            assert raw["code"] == b"\x00\x01\xff"
        elif record["op"] == "put_many_code":
            assert [item["code"] for item in raw["items"]] == [b"abc", b"def"]
            assert all(isinstance(item["code"], str) for item in default["items"])
        else:
            assert raw["items"][0]["code"] == b"ghi"
            assert isinstance(default["items"][0]["code"], str)
            assert raw["items"][1] == {"op": "delete", "key": "a"}
            assert np.array_equal(raw["items"][2]["vector"], np.asarray([1.0, 2.0], dtype=np.float32))


def test_wal_read_records_raw_codes_matches_default(tmp_path):
    path = tmp_path / "raw.wal"
    records = [
        {"op": "put_code", "key": "a", "code": b"\x10\x20", "payload": None},
        {
            "op": "put_many_code",
            "items": [{"key": "b", "code": b"\x30\x40", "payload": {"n": 1}}],
        },
    ]
    wal_module.append_records(path, records, fsync=False)
    default = list(read_records(path))
    raw = list(read_records(path, raw_codes=True))
    assert default[0]["code"] == base64.b64encode(b"\x10\x20").decode("ascii")
    assert raw[0]["code"] == b"\x10\x20"
    assert raw[1]["items"][0]["code"] == b"\x30\x40"
    assert raw != default
    assert wal_module.code_bytes(raw[0]["code"]) == b"\x10\x20"
    assert wal_module.code_bytes(default[0]["code"]) == b"\x10\x20"
