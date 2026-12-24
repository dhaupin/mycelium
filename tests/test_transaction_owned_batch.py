"""Transactions hand owned copies to the store at commit without double cloning."""

from __future__ import annotations

import numpy as np

from mycelium import MyceliumDB


def _db(tmp_path, name="owned.myc"):
    return MyceliumDB.open(
        tmp_path / name,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def test_transaction_commit_uses_the_owned_batch_path(tmp_path):
    db = _db(tmp_path)
    try:
        calls = []
        original = db.store._write_put_rows

        def spy(rows):
            calls.append(list(rows))
            return original(rows)

        db.store._write_put_rows = spy
        with db.transaction() as tx:
            tx.put("a", [1, 0, 0, 0], {"v": 1})
            tx.put("b", [0, 1, 0, 0], {"v": 2})
        assert len(calls) == 1
        assert {row[0] for row in calls[0]} == {"a", "b"}
        assert sorted(db.keys()) == ["a", "b"]
    finally:
        db.close()


def test_transaction_commit_keeps_the_mapping_path_for_deletes(tmp_path):
    db = _db(tmp_path, "mixed.myc")
    try:
        db.put("old", [1, 0, 0, 0], {"v": 0})
        calls = []
        original = db.store._write_batch_owned

        def spy(operations):
            calls.append(list(operations))
            return original(operations)

        db.store._write_batch_owned = spy
        with db.transaction() as tx:
            tx.delete("old")
            tx.put("new", [0, 1, 0, 0], {"v": 1})
        assert len(calls) == 1
        assert {item["op"] for item in calls[0]} == {"put", "delete"}
        assert sorted(db.keys()) == ["new"]
    finally:
        db.close()


def test_public_write_batch_still_uses_the_copying_boundary(tmp_path):
    db = _db(tmp_path, "public.myc")
    try:
        calls = []
        original = db.store._write_batch_owned
        db.store._write_batch_owned = lambda operations: calls.append(1) or original(
            operations
        )
        db.write_batch(
            [{"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}}]
        )
        assert calls == []
    finally:
        db.close()


def test_transaction_stages_owned_copies_before_commit(tmp_path):
    db = _db(tmp_path, "copies.myc")
    try:
        vector = np.array([1.0, 0.0, 0.0, 0.0])
        payload = {"v": 1, "nested": {"ok": True}}
        tx = db.transaction()
        tx.put("a", vector, payload)
        # Mutating the caller's objects after staging must not touch staged data.
        vector[:] = 9.0
        payload["v"] = 99
        payload["nested"]["ok"] = False
        tx.commit()
        stored_vector, stored_payload = db.get("a")
        assert np.array_equal(stored_vector, np.array([1.0, 0.0, 0.0, 0.0]))
        assert stored_payload == {"v": 1, "nested": {"ok": True}}
    finally:
        db.close()


def test_fresh_transaction_learns_the_store_vector_dtype(tmp_path):
    db = _db(tmp_path, "dtype.myc")
    with db.transaction() as tx:
        tx.put("a", [1.0, 0.0, 0.0, 0.0], {"v": 1})
    assert db.store.vector_dtype == np.dtype(np.float64)
    db.close()
    reopened = MyceliumDB.open(tmp_path / "dtype.myc", dim=4, load_vectors=True)
    try:
        assert reopened.get("a")[0].dtype == np.dtype(np.float64)
    finally:
        reopened.close()


def test_owned_transaction_commit_updates_a_loaded_payload_index(tmp_path):
    db = _db(tmp_path, "index.myc")
    try:
        db.put("old", [1, 0, 0, 0], {"v": 0})
        db.build_payload_index()
        with db.transaction() as tx:
            tx.put("a", [1, 0, 0, 0], {"v": 1})
            tx.put("b", [0, 1, 0, 0], {"v": 1})
            tx.delete("old")
        page = db.scan(where={"v": 1}, limit=10)
        assert sorted(item.key for item in page.items) == ["a", "b"]
        assert db.store.payload_candidates({"v": 1}) is not None
    finally:
        db.close()


def test_owned_transaction_commit_matches_public_write_batch(tmp_path):
    left = _db(tmp_path, "left.myc")
    right = _db(tmp_path, "right.myc")
    try:
        operations = [
            {"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"v": 1}},
            {"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"v": 2}},
            {"op": "delete", "key": "a"},
        ]
        left.write_batch(operations)
        with right.transaction() as tx:
            tx.put("a", [1, 0, 0, 0], {"v": 1})
            tx.put("b", [0, 1, 0, 0], {"v": 2})
            tx.delete("a")
        assert sorted(left.keys()) == sorted(right.keys()) == ["b"]
        left_vector, left_payload = left.store.get("b")
        right_vector, right_payload = right.store.get("b")
        assert np.array_equal(left_vector, right_vector)
        assert left_payload == right_payload == {"v": 2}
    finally:
        left.close()
        right.close()
