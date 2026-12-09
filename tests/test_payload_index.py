"""T57: payload-index candidate planning and index-assisted search."""

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import matches
from mycelium.payload_index import PayloadIndex, canonical, candidate_keys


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


def test_index_invalidates_on_put_delete_and_reopen(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
            [{"bucket": 1}, {"bucket": 2}, {"bucket": 1}],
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
