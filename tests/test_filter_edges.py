"""T56 break-hunt: payload-filter edge cases and lifecycle interaction."""

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where, matches


def test_missing_fields_and_non_object_payloads():
    assert not matches({"a": 1}, {"b": {"$ne": 2}})
    assert not matches({"a": 1}, {"b": {"$nin": [2]}})
    assert not matches({"a": 1}, {"b": {"$gt": 0}})
    assert not matches(None, {"b": {"$ne": 2}})
    assert not matches([1, 2], {"b": 1})
    assert matches(None, {"b": {"$exists": False}})
    assert matches([1, 2], {"b": {"$exists": False}})


def test_operator_object_validation():
    with pytest.raises(ValueError, match="mix"):
        compile_where({"a": {"$eq": 1, "b": 2}})
    with pytest.raises(ValueError, match="\\$in"):
        compile_where({"a": {"$in": "not-a-list"}})
    with pytest.raises(ValueError, match="\\$exists"):
        compile_where({"a": {"$exists": "yes"}})
    with pytest.raises(ValueError, match="unknown"):
        compile_where({"a": {"$wat": 1}})
    with pytest.raises(ValueError, match="\\$and"):
        compile_where({"$and": {"a": 1}})
    with pytest.raises(ValueError, match="object"):
        compile_where({"$and": [1]})


def test_empty_where_matches_everything_and_empty_combinators():
    assert matches({"a": 1}, {})
    assert matches({"a": 1}, {"$and": []})
    assert not matches({"a": 1}, {"$or": []})
    assert matches({"a": 1}, {"$or": [{"b": 2}, {"a": 1}]})
    assert matches({"a": 1}, {"$and": [{"a": 1}, {"a": {"$gte": 1}}]})


def test_unorderable_comparisons_fail_closed():
    assert not matches({"a": "1"}, {"a": {"$gt": 0}})
    assert not matches({"a": None}, {"a": {"$lt": 1}})
    assert not matches({"a": True}, {"a": {"$gt": "x"}})
    assert not matches({"a": True}, {"a": {"$gt": 0}})


def test_json_scalar_equality_does_not_confuse_bool_and_int():
    assert not matches({"a": True}, {"a": 1})
    assert not matches({"a": 1}, {"a": True})
    assert matches({"a": 1}, {"a": 1.0})
    assert not matches({"a": True}, {"a": {"$in": [1]}})
    assert matches({"a": {"tag": "x"}}, {"a": {"tag": "x"}})
    assert not matches({"a": {"tag": "x"}}, {"a": {"tag": "y"}})


def test_filtered_search_after_delete_and_reopen(tmp_path):
    path = tmp_path / "db.npz"
    vectors = np.arange(16, dtype=float).reshape(8, 2)
    payloads = [{"bucket": index % 2, "i": index} for index in range(8)]
    with MyceliumDB.open(path, dim=2, auto_flush=False) as db:
        db.put_many([f"k{index}" for index in range(8)], vectors, payloads)
        db.delete("k1")
        assert [hit.key for hit in db.search(vectors[0], k=8, where={"bucket": 1})] == [
            "k3",
            "k5",
            "k7",
        ]
    with MyceliumDB.open(path, dim=2, readonly=True) as db:
        hits = db.search(vectors[0], k=8, where={"bucket": 1})
        assert [hit.key for hit in hits] == ["k3", "k5", "k7"]
    with MyceliumDB.open(path, dim=2, auto_flush=False) as db:
        db.put("k9", [100.0, 100.0], {"bucket": 1})
        assert [hit.key for hit in db.search(vectors[0], k=8, where={"bucket": 1})] == [
            "k3",
            "k5",
            "k7",
            "k9",
        ]


def test_filtered_search_on_portable_handle(tmp_path):
    source = tmp_path / "db.npz"
    portable = tmp_path / "db.mycs"
    with MyceliumDB.open(source, dim=8, auto_flush=False) as db:
        db.put("a", [0.0] * 8, {"bucket": 1})
        db.put("b", [1.0] * 8, {"bucket": 2})
        db.export_portable(portable)
    with MyceliumDB.open_portable(portable) as db:
        hits = db.search([0.0] * 8, k=2, where={"bucket": 2})
        assert [hit.key for hit in hits] == ["b"]


def test_closed_and_empty_filtered_search(tmp_path):
    path = tmp_path / "db.npz"
    db = MyceliumDB.open(path, dim=2)
    assert db.search([0.0, 0.0], where={"bucket": 1}) == []
    db.close()
    with pytest.raises(RuntimeError, match="closed"):
        db.search([0.0, 0.0], where={"bucket": 1})


def test_filter_validation_happens_before_empty_shortcut(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=2) as db:
        with pytest.raises(ValueError, match="unknown"):
            db.search([0.0, 0.0], where={"bucket": {"$bogus": 1}})


def test_approximate_index_filter_only_returns_matching_candidates(tmp_path):
    rng = np.random.default_rng(7)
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
        assert all(hit.payload["bucket"] == 1 for hit in hits)
        assert len(hits) <= 5
