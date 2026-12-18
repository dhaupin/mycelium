"""T56: payload predicates and filtered vector search."""

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where, matches


def test_scalar_and_operator_predicates():
    payload = {"bucket": 2, "source": "a", "score": 0.75}
    assert matches(payload, {"bucket": 2})
    assert matches(payload, {"bucket": {"$eq": 2}})
    assert matches(payload, {"bucket": {"$ne": 3}})
    assert matches(payload, {"source": {"$in": ["a", "b"]}})
    assert matches(payload, {"source": {"$nin": ["b", "c"]}})
    assert matches(payload, {"score": {"$gt": 0.5, "$lte": 0.75}})
    assert matches(payload, {"source": {"$exists": True}})
    assert matches(payload, {"missing": {"$exists": False}})


def test_missing_and_non_object_payloads_fail_closed():
    assert not matches({"bucket": 2}, {"missing": {"$ne": 3}})
    assert not matches({"bucket": 2}, {"missing": {"$nin": [3]}})
    assert not matches({"bucket": 2}, {"missing": {"$gt": 1}})
    assert not matches(None, {"bucket": 2})
    assert not matches("payload", {"bucket": 2})
    assert matches(None, {"bucket": {"$exists": False}})


def test_and_or_and_invalid_filters():
    payload = {"bucket": 2, "source": "a"}
    assert matches(payload, {"$and": [{"bucket": 2}, {"source": "a"}]})
    assert matches(payload, {"$or": [{"bucket": 9}, {"source": "a"}]})
    assert not matches(payload, {"$or": []})
    assert matches(payload, {"$and": []})
    with pytest.raises(ValueError, match="boolean"):
        compile_where({"bucket": {"$exists": 1}})
    with pytest.raises(ValueError, match="list"):
        compile_where({"bucket": {"$in": 2}})
    with pytest.raises(ValueError, match="unknown"):
        compile_where({"bucket": {"$bogus": 2}})
    with pytest.raises(ValueError, match="object"):
        compile_where([])
    with pytest.raises(ValueError, match="unknown top-level"):
        compile_where({"$bogus": []})


def test_filtered_search_keeps_filter_before_top_k(tmp_path):
    vectors = np.arange(20, dtype=float).reshape(10, 2)
    payloads = [{"bucket": index % 2, "i": index} for index in range(10)]
    with MyceliumDB.open(tmp_path / "db.npz", dim=2, auto_flush=False) as db:
        db.put_many([f"k{index}" for index in range(10)], vectors, payloads)
        unfiltered = db.search(vectors[0], k=3)
        filtered = db.search(vectors[0], k=3, where={"bucket": 1})
        assert [hit.key for hit in unfiltered] == ["k0", "k1", "k2"]
        assert [hit.key for hit in filtered] == ["k1", "k3", "k5"]
        assert all(hit.payload["bucket"] == 1 for hit in filtered)
        assert db.search(vectors[0], k=3, where={"bucket": 99}) == []


def test_filtered_search_batch_forwards_kwargs(tmp_path, monkeypatch):
    vectors = np.arange(20, dtype=float).reshape(10, 2)
    payloads = [{"bucket": index % 2, "i": index} for index in range(10)]
    with MyceliumDB.open(tmp_path / "db.npz", dim=2, auto_flush=False) as db:
        db.put_many([f"k{index}" for index in range(10)], vectors, payloads)
        seen = []
        original = db.store.nearest_batch_keys

        def spy(queries, k, keys=None, **kwargs):
            seen.append(kwargs)
            return original(queries, k, keys=keys)

        monkeypatch.setattr(db.store, "nearest_batch_keys", spy)
        rows = db.search_batch(
            [vectors[0], vectors[2]], k=2, where={"bucket": 1}, ef_search=32
        )
        assert seen == [{"ef_search": 32}]
        assert [[hit.key for hit in row] for row in rows] == [
            ["k1", "k3"],
            ["k1", "k3"],
        ]


def test_filtered_search_on_empty_database_returns_empty(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=2) as db:
        assert db.search([0.0, 0.0], where={"bucket": 1}) == []


def test_filtered_search_rejects_bad_k_and_filter(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=2, auto_flush=False) as db:
        db.put("a", [0.0, 0.0], {"bucket": 1})
        with pytest.raises(ValueError, match="positive"):
            db.search([0.0, 0.0], k=0, where={"bucket": 1})
        with pytest.raises(ValueError, match="unknown"):
            db.search([0.0, 0.0], where={"bucket": {"$bogus": 1}})
