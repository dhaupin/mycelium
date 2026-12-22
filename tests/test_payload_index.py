"""T57: payload-index candidate planning and index-assisted search."""

import json

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import matches
from mycelium.payload_index import (
    PayloadIndex,
    canonical,
    candidate_count,
    candidate_keys,
    exact_candidate_count,
    exact_candidate_count_in_range,
    exact_candidate_keys,
)
from mycelium.store import MyceliumKV
from mycelium.store.kv import _payload_digest


PAYLOADS = [
    {"bucket": 1, "i": 0, "source": "a"},
    {"bucket": 0, "i": 1, "source": "b"},
    {"bucket": 1, "i": 2, "source": "a"},
    {"bucket": 2, "i": 3, "source": "b"},
    {"bucket": 1, "i": 4, "source": "a"},
]
KEYS = [f"k{index}" for index in range(len(PAYLOADS))]


def make_index():
    return PayloadIndex(KEYS, PAYLOADS)


def test_canonical_uses_json_equality():
    assert canonical(1) == canonical(1.0)
    assert canonical(-0.0) == canonical(0)
    assert canonical(True) != canonical(1)
    assert canonical("1") != canonical(1)
    assert canonical(None) == canonical(None)
    assert canonical({"a": [1, True]}) == canonical({"a": [1.0, True]})
    assert canonical({"a": 1}) != canonical({"a": 2})


def test_payload_index_lookup_exists_and_stats():
    index = make_index()
    assert index.lookup("bucket", 1) == {"k0", "k2", "k4"}
    assert index.lookup("bucket", 1.0) == {"k0", "k2", "k4"}
    assert index.lookup("missing", 1) == set()
    assert index.exists("source") == set(KEYS)
    assert index.exists("missing") == set()
    assert index.all_keys == set(KEYS)
    assert index.stats() == {
        "keys": 5,
        "fields": 3,
        "values": 10,
        "postings": 15,
    }


def test_payload_index_state_round_trip():
    index = make_index()
    state = index.to_state()
    assert state["schema"] == "mycelium-payload-index@1"
    assert state["fields"]["bucket"][0] == {"value": ["number", 0], "keys": ["k1"]}
    restored = PayloadIndex.from_state(KEYS, state)
    assert restored.stats() == index.stats()
    for where in (
        {"bucket": 1},
        {"bucket": {"$ne": 1}},
        {"i": {"$gte": 2}},
        {"source": {"$gte": "b"}},
        {"$or": [{"bucket": 0}, {"i": {"$gt": 3}}]},
    ):
        assert candidate_keys(where, restored) == candidate_keys(where, index)


def test_payload_index_state_round_trip_nested_values():
    payloads = [
        {"tags": ["x", 1], "meta": {"z": True}, "none": None},
        {"tags": ["x", 1], "meta": {"z": False}, "none": None},
        {"tags": ["y", 2], "meta": {"z": True}, "none": None},
    ]
    index = PayloadIndex(["a", "b", "c"], payloads)
    restored = PayloadIndex.from_state(["a", "b", "c"], index.to_state())
    assert restored.stats() == index.stats()
    assert candidate_keys({"tags": ["x", 1]}, restored) == {"a", "b"}
    assert candidate_keys({"meta": {"z": True}}, restored) == {"a", "c"}
    assert candidate_keys({"none": None}, restored) == {"a", "b", "c"}


def test_candidate_planner_supported_operators():
    index = make_index()
    assert candidate_keys({"bucket": 1}, index) == {"k0", "k2", "k4"}
    assert candidate_keys({"bucket": {"$eq": 1}}, index) == {"k0", "k2", "k4"}
    assert candidate_keys({"bucket": {"$in": [0, 2]}}, index) == {"k1", "k3"}
    assert candidate_keys({"bucket": {"$in": []}}, index) == set()
    assert candidate_keys({"source": {"$exists": True}}, index) == set(KEYS)
    assert candidate_keys({"missing": {"$exists": False}}, index) == set(KEYS)
    assert candidate_keys({"$and": [{"bucket": 1}, {"source": "a"}]}, index) == {
        "k0",
        "k2",
        "k4",
    }
    assert candidate_keys({"$or": [{"bucket": 0}, {"bucket": 2}]}, index) == {
        "k1",
        "k3",
    }
    assert candidate_keys({"$and": []}, index) is None
    assert candidate_keys({"$or": []}, index) == set()


def test_candidate_planner_ordered_and_negative_operators():
    index = make_index()
    assert candidate_keys({"i": {"$gt": 2}}, index) == {"k3", "k4"}
    assert candidate_keys({"i": {"$gte": 2}}, index) == {"k2", "k3", "k4"}
    assert candidate_keys({"i": {"$lt": 2}}, index) == {"k0", "k1"}
    assert candidate_keys({"i": {"$lte": 2}}, index) == {"k0", "k1", "k2"}
    assert candidate_keys({"source": {"$gte": "b"}}, index) == {"k1", "k3"}
    assert candidate_keys({"bucket": {"$ne": 1}}, index) == {"k1", "k3"}
    assert candidate_keys({"bucket": {"$nin": [1, 2]}}, index) == {"k1"}
    assert candidate_keys({"missing": {"$ne": 1}}, index) == set()
    assert candidate_keys({"missing": {"$nin": [1]}}, index) == set()
    assert candidate_keys({"i": {"$gt": True}}, index) is None
    assert candidate_keys({"i": {"$gt": [1]}}, index) is None
    assert candidate_keys({"i": {"$gt": "1"}}, index) == set()
    assert candidate_keys(
        {"$and": [{"bucket": {"$gte": 1}}, {"i": {"$lt": 3}}]}, index
    ) == {"k0", "k2"}
    assert candidate_keys(
        {"$or": [{"i": {"$lt": 1}}, {"i": {"$gt": 3}}]}, index
    ) == {"k0", "k4"}
    assert candidate_keys(
        {"$and": [{"missing": {"$exists": False}}, {"i": {"$gt": 0}}]}, index
    ) == {"k1", "k2", "k3", "k4"}
    assert candidate_keys(
        {"$and": [{"bucket": {"$exists": False}}, {"i": {"$gt": 0}}]}, index
    ) == set()


def test_candidate_planner_falls_back_for_unsupported_operands():
    index = make_index()
    assert candidate_keys({"$and": []}, index) is None
    assert candidate_keys({"$and": [{"i": {"$gt": True}}, {"source": {"$ne": "a"}}]}, index) == {
        "k1",
        "k3",
    }
    assert candidate_keys({}, index) is None


def test_candidate_planner_is_a_superset_of_real_matches():
    index = make_index()
    filters = [
        {"bucket": 1},
        {"bucket": {"$in": [0, 2]}},
        {"source": {"$exists": False}},
        {"$and": [{"bucket": 1}, {"i": {"$gte": 2}}]},
        {"$or": [{"bucket": 0}, {"i": {"$lt": 2}}]},
        {"$and": [{"bucket": 1}, {"i": {"$ne": 2}}]},
        {"$or": [{"bucket": 1}, {"i": {"$gt": 2}}]},
    ]
    for where in filters:
        expected = {
            key for key, payload in zip(KEYS, PAYLOADS) if matches(payload, where)
        }
        candidates = candidate_keys(where, index)
        if candidates is not None:
            assert expected <= candidates, where


def test_exact_candidate_planner_matches_real_matches_or_falls_back():
    index = make_index()
    filters = [
        {"bucket": 1},
        {"bucket": {"$eq": 1}},
        {"bucket": {"$ne": 1}},
        {"bucket": {"$in": [0, 2]}},
        {"bucket": {"$nin": [0, 2]}},
        {"source": {"$exists": False}},
        {"i": {"$gte": 2, "$lt": 4}},
        {"$and": [{"bucket": 1}, {"i": {"$gte": 2}}]},
        {"$or": [{"bucket": 0}, {"i": {"$lt": 2}}]},
        {"$and": [{"bucket": 1}, {"i": {"$ne": 2}}]},
        {"$or": [{"bucket": 1}, {"i": {"$gt": 2}}]},
    ]
    for where in filters:
        expected = {
            key for key, payload in zip(KEYS, PAYLOADS) if matches(payload, where)
        }
        assert exact_candidate_keys(where, index) == expected, where
    assert exact_candidate_keys({"$or": []}, index) == set()
    assert exact_candidate_keys({"$and": []}, index) is None
    assert exact_candidate_keys({"$and": [{"bucket": 1}, {"i": {"$gt": True}}]}, index) is None
    assert exact_candidate_keys({"bucket": {"$gt": [1]}}, index) is None
    assert exact_candidate_keys({"bucket": {"$in": [1, [2]]}}, index) is None
    assert exact_candidate_keys({"bucket": {"$eq": {"x": 1}}}, index) is None
    assert exact_candidate_keys({"bucket": 1, "i": {"$gt": 1.5}}, index) == {"k2", "k4"}


def test_exact_range_candidates_use_one_shared_ordered_slice(monkeypatch):
    payloads = [
        {"n": 0, "s": "a"},
        {"n": 1, "s": "b"},
        {"n": 2, "s": "a"},
        {"n": 3, "s": "c"},
        {"n": 4, "s": "b"},
        {"n": 5, "s": "d"},
        {"n": 2.0, "s": "a"},
        {"n": None, "s": "b"},
        {"s": "z"},
        {},
    ]
    keys = [f"k{index}" for index in range(len(payloads))]
    index = PayloadIndex(keys, payloads)

    def fail(*args, **kwargs):
        raise AssertionError("built one key set per range bound")

    monkeypatch.setattr(index, "ordered", fail)
    cases = [
        {"n": {"$gte": 2, "$lt": 5}},
        {"n": {"$gt": 2, "$lte": 5}},
        {"n": {"$gte": 1, "$gte": 3, "$lt": 5}},
        {"n": {"$gte": 5, "$lt": 2}},
        {"s": {"$gte": "b", "$lt": "d"}},
        {"n": {"$gte": 1, "$lt": 5, "$ne": 2}},
        {"$and": [{"n": {"$gte": 1}}, {"n": {"$lt": 5}}]},
        {
            "$and": [
                {"$and": [{"n": {"$gte": 1}}, {"n": {"$lt": 5}}]},
                {"n": {"$gt": 2}},
            ]
        },
        {"$and": [{"n": {"$gte": 1}}, {"s": {"$lt": "d"}}]},
    ]
    for where in cases:
        expected = {
            key
            for key, payload in zip(keys, payloads)
            if matches(payload, where)
        }
        assert exact_candidate_keys(where, index) == expected, where
        assert candidate_keys(where, index) == expected, where
    assert exact_candidate_keys({"n": {"$gt": 0, "$lt": "z"}}, index) == set()
    assert candidate_keys({"n": {"$gt": 0, "$lt": "z"}}, index) == set()
    assert exact_candidate_keys({"n": {"$gt": True}}, index) is None
    assert candidate_keys({"n": {"$gt": [1]}}, index) is None


def test_candidate_count_matches_candidate_keys_for_counted_shapes():
    keys = [f"k{index}" for index in range(8)]
    payloads = [
        {"n": 0, "s": "a"},
        {"n": 1, "s": "b"},
        {"n": 1.0, "s": None},
        {"n": 2},
        {"n": None, "s": "a"},
        {"s": "b"},
        {},
        {"n": 3, "s": "a"},
    ]
    index = PayloadIndex(keys, payloads)
    filters = [
        {"n": 1},
        {"n": {"$eq": 1}},
        {"n": {"$ne": 1}},
        {"n": {"$gt": 1}},
        {"n": {"$gte": 1, "$lt": 4}},
        {"n": {"$in": [1, 1.0, 3]}},
        {"n": {"$nin": [1, 3]}},
        {"s": {"$exists": True}},
        {"s": {"$exists": False}},
        {"$and": [{"n": {"$ne": None}}, {"n": {"$ne": 1}}]},
        {"$and": [{"n": {"$ne": 1}}, {"n": {"$ne": 3}}]},
        {"$or": [{"n": None}, {"n": {"$exists": False}}]},
        {"$or": [{"n": 0}, {"n": 1}]},
        {"$or": [{"n": 0}, {"n": 0}]},
    ]
    for where in filters:
        expected = candidate_keys(where, index)
        counted = candidate_count(where, index)
        assert counted is not None, where
        assert expected is not None, where
        assert counted == len(expected), where
    assert candidate_count(
        {"$and": [{"n": {"$ne": None}}, {"n": {"$ne": 1}}]}, index
    ) == 3
    assert candidate_count(
        {"$or": [{"n": None}, {"n": {"$exists": False}}]}, index
    ) == 3
    assert candidate_count({"$and": [{"n": 1}, {"s": "a"}]}, index) is None
    assert candidate_count({"$or": [{"n": 0}, {"s": "a"}]}, index) is None
    assert candidate_count({"$and": [{"n": 1}]}, index) is None
    assert candidate_count(None, index) is None


def test_payload_candidate_count_avoids_compound_candidate_sets(
    tmp_path, monkeypatch
):
    import mycelium.store.kv as kv

    with MyceliumDB.open(
        tmp_path / "count.npz", dim=2, auto_flush=False
    ) as db:
        db.put_many(
            ["a", "b", "c", "d"],
            [[1.0, 0.0]] * 4,
            [{"bucket": 1}, {"bucket": 2}, {"bucket": None}, {}],
        )
        store = db.store

        def fail_keys(where):
            raise AssertionError("candidate_keys materialized a key set")

        monkeypatch.setattr(kv, "candidate_keys", fail_keys)
        assert store.payload_candidate_count(
            {"$and": [{"bucket": {"$ne": None}}, {"bucket": {"$ne": 1}}]}
        ) == 1
        assert store.payload_candidate_count(
            {"$or": [{"bucket": None}, {"bucket": {"$exists": False}}]}
        ) == 2
        assert store.payload_index_stats()["built"] is True


def test_exact_candidate_count_matches_exact_keys_or_falls_back():
    payloads = [
        {"n": 0, "s": "a", "flag": True, "note": None},
        {"n": 1, "s": "b", "flag": False},
        {"n": 1.0, "s": "a"},
        {"n": 2.5, "s": "c", "flag": True},
        {"n": -1, "s": "b"},
        {"n": float("inf"), "s": "z"},
        {"n": 0, "s": "a", "flag": True},
        {"s": "a"},
        {},
        None,
    ]
    keys = [f"k{index}" for index in range(len(payloads))]
    index = PayloadIndex(keys, payloads)
    filters = [
        {"n": 0},
        {"n": 1.0},
        {"s": "a"},
        {"note": None},
        {"n": {"$eq": 1}},
        {"n": {"$ne": 1}},
        {"n": {"$in": [0, 0.0, 1, 1.0, True]}},
        {"n": {"$nin": [0, 1]}},
        {"s": {"$in": []}},
        {"s": {"$nin": []}},
        {"n": {"$exists": True}},
        {"n": {"$exists": False}},
        {"missing": {"$exists": False}},
        {"n": {"$gt": 0}},
        {"n": {"$gte": 0}},
        {"n": {"$lt": 1.0}},
        {"n": {"$lte": 1.0}},
        {"n": {"$gt": -2, "$lte": 2.5}},
        {"n": {"$gte": 0, "$gte": 100}},
        {"n": {"$gt": 0, "$lt": "z"}},
        {"s": {"$gte": "a", "$lt": "c"}},
        {"n": {"$gt": True}},
        {"n": {"$gt": [1]}},
        {"n": {"$eq": float("nan")}},
        {"n": {"$eq": float("inf")}},
        {"n": {"$in": [1, [2]]}},
        {"n": {"$regex": "^1"}},
        {"n": {}},
        {"$and": [{"n": 0}]},
        {"$or": [{"n": 0}, {"n": 1}]},
        {"n": 0, "s": "a"},
        {},
        None,
    ]
    for where in filters:
        expected = exact_candidate_keys(where, index)
        counted = exact_candidate_count(where, index)
        if expected is None:
            assert counted is None, where
        elif counted is not None:
            assert counted == len(expected), where
    assert exact_candidate_count({"$and": [{"n": 0}]}, index) is None
    assert exact_candidate_count({"$or": [{"n": 0}, {"n": 1}]}, index) is None


def test_exact_candidate_count_in_range_respects_key_bounds():
    keys = [f"k{index:02d}" for index in range(12)]
    payloads = [
        {"n": index % 4, "s": "ab"[index % 2], "b": index % 3 == 0}
        for index in range(12)
    ]
    index = PayloadIndex(keys, payloads)
    filters = [
        {"n": 1},
        {"n": {"$eq": 1}},
        {"n": {"$ne": 1}},
        {"n": {"$gt": 1}},
        {"n": {"$gte": 1, "$lt": 4}},
        {"n": {"$in": [1, 1.0, 3]}},
        {"n": {"$nin": [1, 3]}},
        {"s": {"$exists": True}},
        {"s": {"$exists": False}},
        {"missing": {"$exists": False}},
        {"missing": {"$exists": True}},
        {"n": {"$in": []}},
        {"$and": [{"n": 1}]},
        {"$and": [{"n": {"$ne": 1}}, {"n": {"$ne": 3}}]},
        {"$and": [{"n": {"$ne": None}}, {"n": {"$ne": 1}}]},
    ]
    bounds = [(None, None), ("k02", "k09"), ("k05", None), (None, "k04")]
    for where in filters:
        for low, high in bounds:
            expected = sum(
                1
                for key, payload in zip(keys, payloads)
                if (low is None or key >= low)
                and (high is None or key < high)
                and matches(payload, where)
            )
            counted = exact_candidate_count_in_range(where, index, low, high)
            if where == {"$and": [{"n": 1}]} or len(where) > 1:
                assert counted is None
            else:
                assert counted == expected, (where, low, high)


def test_exact_candidate_count_in_range_handles_empty_and_invalid():
    index = PayloadIndex(["a", "b"], [{"n": 1}, {"n": 2}])
    assert exact_candidate_count_in_range({"n": 1}, index, "b", "c") == 0
    assert exact_candidate_count_in_range({"n": 1}, index, "b", "b") == 0
    assert exact_candidate_count_in_range({"n": 1}, index, 1, None) is None
    assert exact_candidate_count_in_range({"n": 1}, index, None, 1) is None
    assert exact_candidate_count_in_range(None, index, None, None) is None
    assert exact_candidate_count_in_range({"n": {"$bogus": 1}}, index, None, None) is None


def test_index_assisted_search_matches_full_scan(tmp_path):
    vectors = np.arange(40, dtype=float).reshape(10, 4)
    payloads = [{"bucket": index % 2, "i": index} for index in range(10)]
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        db.put_many([f"k{index}" for index in range(10)], vectors, payloads)
        assert db.plan_filter({"bucket": 1})["mode"] == "index"
        assert db.plan_filter({"bucket": {"$ne": 1}})["mode"] == "index"
        hits = db.search(vectors[0], k=10, where={"bucket": 1})
        assert [hit.key for hit in hits] == ["k1", "k3", "k5", "k7", "k9"]
        assert all(hit.payload["bucket"] == 1 for hit in hits)
        assert db.payload_index_stats()["built"] is True
        compound = db.search(
            vectors[0], k=5, where={"$and": [{"bucket": 1}, {"i": {"$gte": 2}}]}
        )
        assert [hit.key for hit in compound] == ["k3", "k5", "k7", "k9"]
        assert len(compound) == 4
        ranged = db.search(vectors[0], k=10, where={"i": {"$gte": 5}})
        assert [hit.key for hit in ranged] == ["k5", "k6", "k7", "k8", "k9"]
        negative = db.search(vectors[0], k=10, where={"bucket": {"$ne": 1}})
        assert [hit.key for hit in negative] == ["k0", "k2", "k4", "k6", "k8"]


def test_index_tracks_put_delete_and_reopen(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [
                {"bucket": 1, "i": 0},
                {"bucket": 2, "i": 1},
                {"bucket": 1, "i": 2},
            ],
        )
        assert [hit.key for hit in db.search([0, 0, 0, 0], k=3, where={"bucket": 1})] == [
            "a",
            "c",
        ]
        db.put("b", [1, 1, 1, 1], {"bucket": 1})
        assert [hit.key for hit in db.search([0, 0, 0, 0], k=3, where={"bucket": 1})] == [
            "a",
            "b",
            "c",
        ]
        db.delete("a")
        assert [hit.key for hit in db.search([0, 0, 0, 0], k=3, where={"bucket": 1})] == [
            "b",
            "c",
        ]
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        assert [hit.key for hit in db.search([0, 0, 0, 0], k=3, where={"bucket": 1})] == [
            "b",
            "c",
        ]


def test_payload_index_binary_state_round_trip_and_size():
    index = make_index()
    digest = "a" * 64
    blob = index.to_binary(KEYS, digest)
    assert blob.startswith(b"MYPI")
    restored = PayloadIndex.from_binary(KEYS, blob, payload_sha256=digest)
    assert restored.stats() == index.stats()
    for where in (
        {"bucket": 1},
        {"bucket": {"$ne": 1}},
        {"i": {"$gte": 2}},
        {"source": {"$gte": "b"}},
        {"$or": [{"bucket": 0}, {"i": {"$gt": 3}}]},
    ):
        assert candidate_keys(where, restored) == candidate_keys(where, index)

    keys = [f"k{number:05d}" for number in range(2_000)]
    payloads = [
        {"bucket": number % 8, "source": "even" if number % 2 == 0 else "odd", "i": number}
        for number in range(2_000)
    ]
    large = PayloadIndex(keys, payloads)
    state = large.to_state()
    state["payload_sha256"] = digest
    encoded = json.dumps(state, separators=(",", ":")).encode("utf-8")
    binary = large.to_binary(keys, digest)
    assert len(binary) < len(encoded) // 2


def test_snapshot_stores_binary_payload_index_state(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [{"bucket": 1}, {"bucket": 2}, {"bucket": 1}],
        )
        db.build_payload_index()
    with np.load(path, allow_pickle=False) as data:
        raw = data["payload_index"]
        assert raw.dtype == np.uint8
        assert raw.tobytes().startswith(b"MYPI")
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        assert db.payload_index_stats()["built"] is True
        assert db.plan_filter({"bucket": 1})["candidate_count"] == 2


def test_payload_index_reads_legacy_json_snapshot_state(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [{"bucket": 1}, {"bucket": 2}, {"bucket": 1}],
        )
        db.build_payload_index()
    with np.load(path, allow_pickle=False) as data:
        arrays = {key: data[key] for key in data.files}
    meta = json.loads(str(arrays["meta"]))
    state = PayloadIndex(meta["keys"], meta["payloads"]).to_state()
    state["payload_sha256"] = _payload_digest(meta["keys"], meta["payloads"])
    arrays["payload_index"] = np.array(json.dumps(state))
    np.savez_compressed(path, **arrays)
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        assert db.payload_index_stats()["built"] is True
        assert db.plan_filter({"bucket": 1})["candidate_count"] == 2


def test_payload_index_updates_incrementally_on_writes(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [{"bucket": 1, "i": 0}, {"bucket": 1, "i": 1}, {"bucket": 2, "i": 2}],
        )
        db.build_payload_index()
        assert db.payload_index_stats()["built"] is True

        def assert_matches_rebuild():
            index = db.store._payload_index
            rebuilt = PayloadIndex(db.store._keys, db.store._payloads)
            assert index.stats() == rebuilt.stats()
            for where in (
                {"bucket": 1},
                {"bucket": 2},
                {"bucket": {"$ne": 1}},
                {"i": {"$gte": 1}},
                {"$or": [{"bucket": 1}, {"i": {"$lt": 2}}]},
            ):
                assert candidate_keys(where, index) == candidate_keys(
                    where, rebuilt
                )

        assert_matches_rebuild()
        db.put("b", [1, 1, 1, 1], {"bucket": 2, "i": 1})
        assert db.payload_index_stats()["built"] is True
        assert_matches_rebuild()
        db.delete("a")
        assert db.payload_index_stats()["built"] is True
        assert_matches_rebuild()
        db.update("c", payload={"bucket": 1, "i": 2})
        assert db.payload_index_stats()["built"] is True
        assert_matches_rebuild()
        db.write_batch(
            [
                {"op": "put", "key": "d", "vector": [3, 3, 3, 3], "payload": {"bucket": 2}},
                {"op": "delete", "key": "b"},
            ]
        )
        assert db.payload_index_stats()["built"] is True
        assert_matches_rebuild()
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        assert db.payload_index_stats()["built"] is True
        assert db.plan_filter({"bucket": 1})["candidate_count"] == 1
        assert db.plan_filter({"bucket": 2})["candidate_count"] == 1


def test_payload_index_persists_across_reopen(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [
                {"bucket": 1, "i": 0},
                {"bucket": 2, "i": 1},
                {"bucket": 1, "i": 2},
            ],
        )
        built = db.build_payload_index()
        assert built["built"] is True
        assert built["persisted"] is True
        assert built["fields"] == 2
        assert built["postings"] == 6
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        assert db.payload_index_stats() == {
            "built": True,
            "keys": 3,
            "fields": 2,
            "values": 5,
            "postings": 6,
        }
        assert db.plan_filter({"bucket": 1})["mode"] == "index"
        assert db.plan_filter({"i": {"$gte": 2}})["candidate_count"] == 1
        assert [hit.key for hit in db.search([0, 0, 0, 0], k=3, where={"bucket": 1})] == [
            "a",
            "c",
        ]


def test_payload_index_snapshot_state_is_updated_by_wal_replay(tmp_path):
    path = tmp_path / "db.npz"
    store = MyceliumKV(4, path=path, auto_flush=False, fsync=False)
    store.put("a", [0, 0, 0, 0], {"bucket": 1})
    store.build_payload_index()
    store.flush()
    store.put("b", [1, 1, 1, 1], {"bucket": 1})
    store.delete("a")
    loaded = MyceliumKV.load(path, auto_flush=False, fsync=False)
    assert loaded.payload_index_stats() == {
        "built": True,
        "keys": 1,
        "fields": 1,
        "values": 1,
        "postings": 1,
    }
    assert loaded.payload_candidates({"bucket": 1}) == {"b"}


def test_payload_index_state_is_ignored_when_payloads_change(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=2, auto_flush=False) as db:
        db.put("a", [0, 0], {"bucket": 1})
        db.put("b", [1, 1], {"bucket": 2})
        db.build_payload_index()
    with np.load(path, allow_pickle=False) as data:
        arrays = {key: data[key] for key in data.files}
    meta = json.loads(str(arrays["meta"]))
    meta["payloads"][0]["bucket"] = 2
    arrays["meta"] = np.array(json.dumps(meta, allow_nan=False))
    np.savez_compressed(path, **arrays)
    with MyceliumDB.open(path, dim=2, readonly=True) as db:
        assert db.payload_index_stats() == {"built": False}
        assert db.plan_filter({"bucket": 1})["candidate_count"] == 0
        assert [hit.key for hit in db.search([0, 0], k=2, where={"bucket": 1})] == []


def test_index_assisted_approximate_search_is_exact_for_candidates(tmp_path):
    rng = np.random.default_rng(11)
    vectors = rng.normal(size=(48, 16)).astype(float)
    payloads = [{"bucket": index % 3} for index in range(48)]
    with MyceliumDB.open(
        tmp_path / "db.npz",
        dim=16,
        index="e8ivf",
        auto_flush=False,
        nlist=8,
        nprobe=2,
        candidates=100,
    ) as db:
        db.put_many([f"k{index}" for index in range(48)], vectors, payloads)
        hits = db.search(vectors[0], k=5, where={"bucket": 1})
        assert len(hits) == 5
        assert all(hit.payload["bucket"] == 1 for hit in hits)


def test_empty_database_and_empty_candidate_set(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=2) as db:
        assert db.search([0.0, 0.0], where={"bucket": 1}) == []
        assert db.plan_filter({"bucket": 1})["candidate_count"] == 0
    with MyceliumDB.open(tmp_path / "db2.npz", dim=2, auto_flush=False) as db:
        db.put("a", [0.0, 0.0], {"bucket": 1})
        assert db.search([0.0, 0.0], where={"bucket": 99}) == []
        assert db.plan_filter({"bucket": 99})["candidate_count"] == 0
        assert db.plan_filter({"bucket": {"$gt": 0}})["mode"] == "index"
        assert db.payload_index_stats()["built"] is True
    with MyceliumDB.open(tmp_path / "db3.npz", dim=2, auto_flush=False) as db:
        db.put("a", [0.0, 0.0], {"bucket": 1})
        assert db.plan_filter({"bucket": {"$gt": True}})["mode"] == "scan"
        assert db.payload_index_stats() == {"built": False}


def test_payload_index_remove_many_matches_rebuild():
    payloads = [
        {"bucket": 1, "i": 0, "name": "a", "only": 7, "only_name": "gone"},
        {"bucket": 2, "i": 1, "name": "b"},
        {"bucket": 1, "i": 2, "name": "c"},
        None,
        {"bucket": 3, "flag": True},
        {"bucket": 1, "i": 5, "name": "e", "tags": [1, "x"]},
    ]
    keys = [f"k{index}" for index in range(len(payloads))]
    index = PayloadIndex(keys, payloads)
    removed = {"k0", "k2", "k3", "k4"}
    index.remove_many(
        (key, payload)
        for key, payload in zip(keys, payloads)
        if key in removed
    )
    remaining = [
        (key, payload)
        for key, payload in zip(keys, payloads)
        if key not in removed
    ]
    rebuilt = PayloadIndex(
        [key for key, _ in remaining],
        [payload for _, payload in remaining],
    )
    assert index.stats() == rebuilt.stats()
    for where in (
        {"bucket": 1},
        {"bucket": {"$ne": 1}},
        {"i": {"$gte": 1}},
        {"name": {"$exists": True}},
        {"flag": {"$exists": False}},
        {"tags": [1, "x"]},
        {"$or": [{"bucket": 1}, {"i": {"$lt": 3}}]},
    ):
        assert candidate_keys(where, index) == candidate_keys(where, rebuilt)
    assert index._ordered == rebuilt._ordered


def test_bulk_delete_keeps_loaded_payload_index_consistent(tmp_path):
    rng = np.random.default_rng(13)
    count, dim = 360, 8
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"k{index:03d}" for index in range(count)]
    payloads = [
        {"g": index % 4, "n": index, "label": f"x{index % 3}"}
        for index in range(count)
    ]
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=dim, index="flat", auto_flush=False) as db:
        db.put_many(keys, vectors, payloads)
        db.build_payload_index()
        first_removed = set(keys[::5])
        assert db.delete_many(list(first_removed)) == len(first_removed)
        before_where = [
            index
            for index, key in enumerate(keys)
            if key not in first_removed
        ]
        expected_deleted = sum(1 for index in before_where if index >= 300)
        assert db.delete_where({"n": {"$gte": 300}}) == expected_deleted
        remaining = [index for index in before_where if index < 300]
        expected_keys = [keys[index] for index in remaining]
        assert list(db.keys()) == expected_keys
        assert db.payload_index_stats()["keys"] == len(remaining)
        rebuilt = PayloadIndex(db.store._keys, db.store._payloads)
        assert db.payload_index_stats() == {"built": True, **rebuilt.stats()}
        for where in (
            {"g": 1},
            {"n": {"$gte": 280}},
            {"label": "x1"},
            {"$or": [{"g": 0}, {"g": 3}]},
        ):
            assert db.count(where) == sum(
                1 for index in remaining if matches(payloads[index], where)
            )
            hits = db.search(vectors[0], k=3, where=where)
            assert all(matches(hit.payload, where) for hit in hits)
    with MyceliumDB.open(path, dim=dim, readonly=True) as db:
        assert list(db.keys()) == expected_keys
        assert db.payload_index_stats()["built"] is True
        assert db.count({"g": 1}) == sum(
            1 for index in remaining if payloads[index]["g"] == 1
        )


def test_binary_state_rejects_corruption():
    keys = ["a", "b"]
    payloads = [{"x": 1}, {"x": 2}]
    index = PayloadIndex(keys, payloads)
    digest = _payload_digest(keys, payloads)
    state = index.to_binary(keys, digest)
    for bad in (state[:-1], state + b"x", b"NOPE" + state[4:]):
        with pytest.raises(ValueError):
            PayloadIndex.from_binary(keys, bad, payload_sha256=digest)
    with pytest.raises(ValueError):
        PayloadIndex.from_binary(keys, state, payload_sha256="0" * 64)


def test_replace_many_delta_matches_rebuild_across_shapes():
    keys = [f"k{number:02d}" for number in range(12)]
    payloads = [
        {"n": number, "s": f"v{number % 3}", "flag": number % 2 == 0}
        for number in range(12)
    ]
    payloads[0]["note"] = None
    payloads[1]["note"] = "old"
    payloads[2]["tags"] = [1, "x"]
    index = PayloadIndex(keys, payloads)
    current = {key: dict(payload) for key, payload in zip(keys, payloads)}
    changes = [
        ("k00", current["k00"], {"n": 1, "s": "v0", "flag": True, "note": None}, ("n", "s", "flag", "note")),
        ("k01", current["k01"], {"n": 1.0, "s": "v2", "flag": False, "tag": "new"}, ("n", "s", "flag", "note", "tag")),
        ("k02", current["k02"], {"n": 2, "s": "v1", "flag": True}, ("n", "s", "flag", "tags")),
        ("k03", current["k03"], {"n": None, "s": "v0", "flag": False}, ("n", "s", "flag")),
        ("k04", current["k04"], {"n": 4, "s": "v1", "flag": True, "tags": [1, "x"]}, ("n", "s", "flag", "tags")),
        ("k05", current["k05"], {"n": 7, "s": "v2", "flag": False, "note": "x"}, ("n", "s", "flag", "note")),
        ("k06", current["k06"], {"n": 0, "s": "v0", "flag": True}, ("n", "s", "flag")),
        ("k07", current["k07"], {"n": 8, "s": "v0", "flag": False}, ("n", "s", "flag")),
    ]
    for key, _old, new, _fields in changes:
        current[key] = dict(new)
    index.replace_many_delta(changes)
    rebuilt = PayloadIndex(keys, [current[key] for key in keys])
    assert index.stats() == rebuilt.stats()
    assert index._exists == rebuilt._exists
    assert index._values == rebuilt._values
    assert index._ordered == rebuilt._ordered


def test_replace_many_delta_keeps_ordered_duplicates_and_removes_all():
    keys = [f"k{number}" for number in range(8)]
    payloads = [
        {"n": number % 3, "s": f"s{number % 2}", "flag": number == 3}
        for number in range(8)
    ]
    index = PayloadIndex(keys, payloads)
    rebuilt_payloads = [dict(payload) for payload in payloads]
    changes = []
    for key, old in zip(keys[:4], rebuilt_payloads[:4]):
        new = {**old, "n": old["n"] + 10, "s": "z"}
        rebuilt_payloads[int(key[1:])] = new
        changes.append((key, old, new, ("n", "s")))
    # Two keys share a value; removing one must leave the other's ordered entry.
    for key, old in zip(keys[4:6], rebuilt_payloads[4:6]):
        new = {**old}
        new["n"] = 0
        rebuilt_payloads[int(key[1:])] = new
        changes.append((key, old, new, ("n",)))
    index.replace_many_delta(changes)
    rebuilt = PayloadIndex(keys, rebuilt_payloads)
    assert index.stats() == rebuilt.stats()
    assert index._ordered == rebuilt._ordered
    # Remove every ordered number entry left by the delta.
    final = []
    for key, payload in zip(keys, rebuilt_payloads):
        new = dict(payload)
        new.pop("n", None)
        final.append(new)
        changes = [(key, payload, new, ("n",))]
        index.replace_many_delta(changes)
    rebuilt = PayloadIndex(keys, final)
    assert index.stats() == rebuilt.stats()
    assert index._ordered == rebuilt._ordered


def test_exact_candidate_count_handles_same_field_ne_chain():
    payloads = [
        {"bucket": None},
        {"bucket": 1},
        {},
        {"bucket": 1.0},
        {"bucket": "1"},
        {"bucket": 2},
        {"bucket": None},
    ]
    keys = [f"k{index}" for index in range(len(payloads))]
    index = PayloadIndex(keys, payloads)
    filters = [
        {"$and": [{"bucket": {"$ne": None}}, {"bucket": {"$ne": 1}}]},
        {"$and": [{"bucket": {"$ne": 1}}, {"bucket": {"$ne": 1.0}}]},
        {"$and": [{"bucket": {"$ne": None}}]},
        {"$and": [{"bucket": {"$ne": "x"}}, {"bucket": {"$ne": 2}}]},
    ]
    for where in filters:
        expected = sum(1 for payload in payloads if matches(payload, where))
        assert exact_candidate_count(where, index) == expected, where
        exact = exact_candidate_keys(where, index)
        assert exact is not None and len(exact) == expected, where
    unsupported = [
        {"$and": [{"bucket": 1}]},
        {"$and": [{"bucket": {"$ne": 1}}, {"bucket": {"$ne": 2}}, {"n": 1}]},
        {"$and": [{"bucket": {"$ne": [1]}}]},
        {"$and": []},
        {"$or": [{"bucket": 1}, {"bucket": 2}]},
    ]
    for where in unsupported:
        assert exact_candidate_count(where, index) is None, where


def test_exact_candidate_count_handles_same_field_range_and():
    payloads = [
        {"n": -2, "s": "a"},
        {"n": -1, "s": "b"},
        {"n": 0, "s": "a"},
        {"n": 1, "s": "b"},
        {"n": 1.0, "s": "a"},
        {"n": 2, "s": "c"},
        {"n": 2.5, "s": "b"},
        {"n": 3, "s": "c"},
        {"n": None, "s": "a"},
        {"s": "a"},
        {"n": True, "s": "b"},
        {"n": "1", "s": "c"},
    ]
    keys = [f"k{index:02d}" for index in range(len(payloads))]
    index = PayloadIndex(keys, payloads)
    filters = [
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$lt": 3}}]},
        {
            "$and": [
                {"n": {"$gt": -2}},
                {"n": {"$lte": 2}},
                {"n": {"$gte": 1}},
            ]
        },
        {
            "$and": [
                {"n": {"$gte": 1}},
                {"n": {"$gte": 2}},
                {"n": {"$lt": 2.5}},
            ]
        },
        {"$and": [{"n": {"$gte": 0, "$lt": 3}}, {"n": {"$gt": 1}}]},
        {
            "$and": [
                {"n": {"$gte": 0}},
                {"n": {"$lt": 3}},
                {"n": {"$ne": 0}},
            ]
        },
        {
            "$and": [
                {"n": {"$gte": 0}},
                {"n": {"$lt": 3}},
                {"n": {"$ne": 1}},
                {"n": {"$ne": 1.0}},
            ]
        },
        {
            "$and": [
                {"n": {"$gte": 0}},
                {"n": {"$lt": 3}},
                {"n": {"$ne": None}},
                {"n": {"$ne": 2}},
            ]
        },
        {
            "$and": [
                {"n": {"$gte": 0, "$lt": 3, "$ne": 1}},
            ]
        },
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$lt": 2}}, {"n": {"$ne": 5}}]},
        {
            "$and": [
                {"s": {"$gte": "a"}},
                {"s": {"$lt": "c"}},
                {"s": {"$ne": "b"}},
            ]
        },
        {"$and": [{"s": {"$gte": "a"}}, {"s": {"$lt": "c"}}]},
        {
            "$and": [
                {"$and": [{"n": {"$gte": 0}}, {"n": {"$lt": 2}}]},
                {"n": {"$lte": 1}},
            ]
        },
        {"$and": [{"n": {"$gte": 2}}, {"n": {"$lt": 1}}]},
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$lt": "z"}}]},
        {"$and": [{"n": {"$gte": 100}}, {"n": {"$lt": 200}}]},
    ]
    bounds = [(None, None), ("k02", "k09"), ("k05", None), (None, "k04")]
    for where in filters:
        expected = sum(1 for payload in payloads if matches(payload, where))
        assert exact_candidate_count(where, index) == expected, where
        exact = exact_candidate_keys(where, index)
        assert exact is not None and len(exact) == expected, where
        for low, high in bounds:
            in_range = sum(
                1
                for key, payload in zip(keys, payloads)
                if (low is None or key >= low)
                and (high is None or key < high)
                and matches(payload, where)
            )
            assert (
                exact_candidate_count_in_range(where, index, low, high)
                == in_range
            ), (where, low, high)
    unsupported = [
        {"$and": [{"n": 1}]},
        {"$and": [{"n": {"$ne": 1}}, {"n": {"$ne": 2}}, {"n": 1}]},
        {"$and": [{"n": {"$gte": 0}}, {"s": {"$gte": "a"}}]},
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$eq": 1}}]},
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$ne": [1]}}]},
        {"$and": [{"n": {"$gte": 0}}, {"n": {"$in": [1, 2]}}]},
        {"$and": []},
        {"$and": [{"n": {"$gte": True}}]},
        {"$and": [{"n": {"$gte": float("nan")}}]},
        {"$and": [{"n": {"$gte": [1]}}]},
        {"$or": [{"n": {"$gte": 0}}, {"n": {"$lt": 3}}]},
    ]
    for where in unsupported:
        assert exact_candidate_count(where, index) is None, where
        assert (
            exact_candidate_count_in_range(where, index, "k02", "k09") is None
        ), where


def test_cross_field_and_filters_wide_range_with_small_posting(monkeypatch):
    import mycelium.payload_index as payload_index_module

    count = 200
    keys = [f"k{index:03d}" for index in range(count)]
    payloads = [
        {
            "g": "a" if index % 10 == 0 else "b",
            "n": index,
            "s": f"name{index:03d}",
        }
        for index in range(count)
    ]
    index = PayloadIndex(keys, payloads)
    small_posting = {key for key, payload in zip(keys, payloads) if payload["g"] == "a"}
    filters = [
        {"$and": [{"g": "a"}, {"n": {"$gte": 0}}]},
        {"$and": [{"g": "a"}, {"n": {"$lt": count}}]},
        {"$and": [{"g": "a"}, {"n": {"$gte": 10}}]},
        {"$and": [{"g": "a"}, {"n": {"$gte": 150}}]},
        {
            "$and": [
                {"g": "a"},
                {"n": {"$gte": 20}},
                {"n": {"$lt": 180}},
            ]
        },
        {"$and": [{"g": "a"}, {"s": {"$gte": "name100"}}]},
        {"$and": [{"g": "a"}, {"s": {"$lt": "name190"}}]},
        {"$and": [{"g": "a"}, {"n": {"$gte": 10, "$lte": 150}}]},
        {
            "$and": [
                {"g": "a"},
                {"$and": [{"n": {"$gte": 10}}, {"n": {"$lt": 50}}]},
            ]
        },
    ]
    calls = []
    original_range = payload_index_module._range_candidates

    def spy_range_candidates(index_arg, field, bounds, within=None):
        calls.append((field, within))
        return original_range(index_arg, field, bounds, within)

    monkeypatch.setattr(
        payload_index_module, "_range_candidates", spy_range_candidates
    )
    for where in filters:
        expected = {
            key for key, payload in zip(keys, payloads) if matches(payload, where)
        }
        assert exact_candidate_keys(where, index) == expected, where
    assert any(
        field == "n" and within == small_posting for field, within in calls
    )
    assert any(
        field == "s" and within == small_posting for field, within in calls
    )
    mixed_keys = keys + ["m0", "m1", "m2", "m3", "m4"]
    mixed_payloads = payloads + [
        {"g": "a", "n": None},
        {"g": "a"},
        {"g": "a", "n": "50"},
        {"g": "a", "n": True},
        {"g": "a", "n": 99.0},
    ]
    mixed = PayloadIndex(mixed_keys, mixed_payloads)
    for where in filters[:4]:
        expected = {
            key
            for key, payload in zip(mixed_keys, mixed_payloads)
            if matches(payload, where)
        }
        assert exact_candidate_keys(where, mixed) == expected, where
