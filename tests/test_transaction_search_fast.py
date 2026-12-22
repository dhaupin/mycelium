"""Exact transaction search uses base arrays and the staged overlay."""

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where


def _open(path, *, dim=8, index="flat"):
    return MyceliumDB.open(
        path,
        dim=dim,
        index=index,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _seed(db):
    keys = [f"k{index:03d}" for index in range(24)]
    vectors = []
    for index in range(24):
        # Duplicate vectors force equal-distance ties across different keys.
        base = np.zeros(8, dtype=np.float64)
        base[index % 4] = 1.0
        vectors.append(base)
    payloads = [
        {
            "bucket": f"b{index % 3}",
            "n": index,
            "meta": {"tags": [f"t{index}"]},
        }
        for index in range(24)
    ]
    db.put_many(keys, vectors, payloads)
    return keys, np.asarray(vectors), payloads


def _exact_rows(keys, vectors, payloads, query, k, predicate=None):
    rows = []
    for key, vector, payload in zip(keys, vectors, payloads):
        if predicate is not None and not predicate(payload):
            continue
        distance = float(np.sum((vector - query) ** 2))
        rows.append((distance, key, payload))
    rows.sort(key=lambda item: (item[0], item[1]))
    return rows[:k]


def test_transaction_search_uses_base_arrays_without_row_scan(tmp_path):
    db = _open(tmp_path / "fast.npz")
    try:
        keys, vectors, payloads = _seed(db)
        tx = db.transaction()
        query = np.asarray([0.25, -0.5, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0])

        def refuse(*args, **kwargs):
            raise AssertionError("transaction searched through a row scan")

        tx._records_refs = refuse
        expected = _exact_rows(keys, vectors, payloads, query, 7)
        found = tx.search(query, k=7)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in expected
        ]
        assert [item.payload for item in found] == [
            payload for _distance, _key, payload in expected
        ]
        internal = tx._search_refs(query, k=7)
        for item in internal:
            assert item.payload is db.store._payloads[db.store._key_to_id[item.key]]

        budgeted = tx.search_with_budget(query, k=7)
        assert [item.key for item in budgeted.matches] == [
            key for _distance, key, _payload in expected
        ]
        assert budgeted.explain.fallback == "transaction_scan"
        assert budgeted.explain.index == "flat"
        assert budgeted.explain.candidates == len(keys)
        assert budgeted.explain.estimated_recall == 1.0
    finally:
        db.close()


def test_transaction_search_merges_staged_overlay_without_row_scan(tmp_path):
    db = _open(tmp_path / "overlay.npz")
    try:
        keys, vectors, payloads = _seed(db)
        tx = db.transaction()
        staged_existing = {
            "bucket": "b1",
            "n": 101,
            "meta": {"tags": ["staged"]},
        }
        staged_new = {
            "bucket": "b2",
            "n": 202,
            "meta": {"tags": ["new"]},
        }
        tx.put(keys[2], [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0], staged_existing)
        tx.put("k999", [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0], staged_new)
        tx.delete(keys[3])

        def refuse(*args, **kwargs):
            raise AssertionError("transaction searched through a row scan")

        tx._records_refs = refuse
        query = np.asarray([0.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        overlay_keys = [
            key for key in keys if key not in (keys[2], keys[3])
        ] + [keys[2], "k999"]
        overlay_vectors = np.vstack(
            [
                vectors[[i for i, key in enumerate(keys) if key not in (keys[2], keys[3])]],
                np.asarray(
                    [
                        [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                        [0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
                    ]
                ),
            ]
        )
        overlay_payloads = [
            payload
            for key, payload in zip(keys, payloads)
            if key not in (keys[2], keys[3])
        ] + [staged_existing, staged_new]
        expected = _exact_rows(
            overlay_keys, overlay_vectors, overlay_payloads, query, 9
        )

        found = tx.search(query, k=9)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in expected
        ]
        filtered = tx.search(query, k=9, where={"bucket": "b2"})
        expected_filtered = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            query,
            9,
            predicate=lambda payload: payload["bucket"] == "b2",
        )
        assert [(item.key, item.distance) for item in filtered] == [
            (key, distance) for distance, key, _payload in expected_filtered
        ]
        ranged = tx.search(query, k=5, where={"n": {"$gte": 100}})
        expected_ranged = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            query,
            5,
            predicate=lambda payload: payload["n"] >= 100,
        )
        assert [(item.key, item.distance) for item in ranged] == [
            (key, distance) for distance, key, _payload in expected_ranged
        ]

        internal = tx._search_refs(query, k=30)
        by_key = {item.key: item for item in internal}
        assert by_key["k999"].payload is tx._operations["k999"][2]
        for item in internal:
            if item.key == keys[2]:
                assert item.payload is tx._operations[keys[2]][2]
            elif item.key != "k999":
                assert item.payload is db.store._payloads[db.store._key_to_id[item.key]]
        public_new = next(
            item for item in tx.search(query, k=30) if item.key == "k999"
        )
        public_new.payload["meta"]["tags"].append("changed")
        assert public_new.payload is not by_key["k999"].payload
        assert tx._operations["k999"][2]["meta"] == {"tags": ["new"]}

        assert tx._search_candidate_count({"bucket": "b2"}) == 7 + 1
        counts = tx.search_with_budget(query, k=9, where={"bucket": "b2"})
        assert counts.explain.candidates == 7 + 1
        assert [item.key for item in counts.matches] == [
            key for _distance, key, _payload in expected_filtered
        ]
    finally:
        db.close()


def test_transaction_search_stays_exact_on_approximate_index(tmp_path):
    db = _open(tmp_path / "approx.npz", index="e8ivf")
    try:
        keys, vectors, payloads = _seed(db)
        query = np.asarray([0.3, 0.2, -0.4, 0.7, 0.1, -0.2, 0.5, 0.0])
        expected = _exact_rows(keys, vectors, payloads, query, 6)
        transaction = db.transaction()
        found = transaction.search(query, k=6)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in expected
        ]

        staged_payload = {"bucket": "b1", "n": 99}
        transaction.put("extra", query, staged_payload)
        overlay_expected = _exact_rows(
            [*keys, "extra"],
            np.vstack([vectors, query]),
            [*payloads, staged_payload],
            query,
            6,
        )
        found = transaction.search(query, k=6)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in overlay_expected
        ]
    finally:
        db.close()


def test_transaction_search_falls_back_without_internal_arrays(tmp_path):
    db = _open(tmp_path / "fallback.npz")
    try:
        keys, vectors, payloads = _seed(db)
        tx = db.transaction()
        db.store._vector_matrix = None
        expected = _exact_rows(keys, vectors, payloads, np.zeros(8), 5)
        found = tx.search(np.zeros(8), k=5)
        assert [item.key for item in found] == [
            key for _distance, key, _payload in expected
        ]
    finally:
        db.close()


def _overlay_state(db, tx):
    """Return the exact keys, vectors, and payloads visible in ``tx``."""
    store = db.store
    keys = []
    vectors = []
    payloads = []
    for key in store._keys:
        operation = tx._operations.get(key)
        if operation is None:
            index = store._key_to_id[key]
            keys.append(key)
            vectors.append(store._vectors[index])
            payloads.append(store._payloads[index])
        elif operation[0] == "put":
            keys.append(key)
            vectors.append(operation[1])
            payloads.append(operation[2])
    for key, operation in tx._operations.items():
        if operation[0] == "put" and key not in store._key_to_id:
            keys.append(key)
            vectors.append(operation[1])
            payloads.append(operation[2])
    return keys, np.asarray(vectors), payloads


def test_filtered_transaction_search_uses_exact_payload_index_with_overlay(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "indexed.npz")
    try:
        keys, vectors, payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        tx.put(
            keys[3],
            [0.0, 0.5, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b1", "n": 103, "meta": {"tags": ["staged"]}},
        )
        tx.put(
            keys[4],
            [0.0, 0.0, 1.0, 0.5, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b2", "n": 104, "meta": {"tags": ["moved"]}},
        )
        tx.delete(keys[1])
        tx.put(
            "k999",
            [0.0, 0.0, 0.5, 1.0, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b1", "n": 999, "meta": {"tags": ["new"]}},
        )
        tx.put(
            "k998",
            [0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b2", "n": 998, "meta": {"tags": ["other"]}},
        )
        query = np.asarray([0.1, 0.2, 0.3, 0.4, 0.0, 0.0, 0.0, 0.0])
        overlay_keys, overlay_vectors, overlay_payloads = _overlay_state(db, tx)
        original = db.store.exact_payload_candidates
        filters = (
            {"bucket": "b1"},
            {"n": {"$gte": 10}},
            {"bucket": {"$in": ["b1", "b2"]}},
            {"bucket": {"$exists": False}},
            {"$or": [{"bucket": "b1"}, {"n": {"$lt": 2}}]},
            {"$and": [{"bucket": "b1"}, {"n": {"$gte": 0}}]},
        )
        for where in filters:
            assert original(where) is not None
            predicate = compile_where(where)
            expected = _exact_rows(
                overlay_keys,
                overlay_vectors,
                overlay_payloads,
                query,
                100,
                predicate=predicate,
            )
            calls = []

            def spy(where_arg, _original=original, _calls=calls):
                _calls.append(where_arg)
                return _original(where_arg)

            monkeypatch.setattr(db.store, "exact_payload_candidates", spy)
            found = tx.search(query, k=100, where=where)
            assert calls, "filtered search did not ask the exact payload index"
            assert [(item.key, item.distance, item.payload) for item in found] == [
                (key, distance, payload)
                for distance, key, payload in expected
            ]
            assert tx._candidate_count(where) == len(expected)

            internal = tx._search_refs(query, k=100, where=where)
            for item in internal:
                operation = tx._operations.get(item.key)
                if operation is not None and operation[0] == "put":
                    assert item.payload is operation[2]
                else:
                    assert item.payload is db.store._payloads[
                        db.store._key_to_id[item.key]
                    ]
            with monkeypatch.context() as forced_context:
                forced_context.setattr(
                    db.store, "exact_payload_candidates", lambda where: None
                )
                forced = tx.search(query, k=100, where=where)
            assert [
                (item.key, item.distance, item.payload) for item in forced
            ] == [
                (item.key, item.distance, item.payload) for item in found
            ]

            budgeted = tx.search_with_budget(query, k=100, where=where)
            assert [
                (item.key, item.payload) for item in budgeted.matches
            ] == [
                (key, payload)
                for _distance, key, payload in expected
            ]
            assert budgeted.explain.candidates == len(expected)
            assert budgeted.explain.fallback == "transaction_scan"
            assert budgeted.explain.index == "flat"
            assert budgeted.explain.estimated_recall == 1.0

            small = tx.search(query, k=3, where=where)
            assert [(item.key, item.distance) for item in small] == [
                (key, distance) for distance, key, _payload in expected[:3]
            ]

            if found:
                internal_by_key = {item.key: item for item in internal}
                first = found[0]
                target = internal_by_key[first.key].payload
                before = list(target["meta"]["tags"])
                first.payload["meta"]["tags"].append("changed")
                assert target["meta"]["tags"] == before
    finally:
        db.close()


def test_filtered_transaction_search_empty_and_staged_only_matches(tmp_path):
    db = _open(tmp_path / "empty.npz")
    try:
        keys, vectors, payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        tx.put(
            "knew",
            [1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b9", "n": 999, "meta": {"tags": ["only"]}},
        )
        query = np.zeros(8)
        assert db.store.exact_payload_candidates({"bucket": "b9"}) == set()
        found = tx.search(query, k=10, where={"bucket": "b9"})
        assert [item.key for item in found] == ["knew"]
        budgeted = tx.search_with_budget(query, k=10, where={"bucket": "b9"})
        assert [item.key for item in budgeted.matches] == ["knew"]
        assert budgeted.explain.candidates == 1

        assert db.store.exact_payload_candidates({"bucket": "b8"}) == set()
        assert tx.search(query, k=10, where={"bucket": "b8"}) == []
        empty_budget = tx.search_with_budget(query, k=10, where={"bucket": "b8"})
        assert empty_budget.matches == ()
        assert empty_budget.explain.candidates == 0

        tx.delete("knew")
        assert tx.search(query, k=10, where={"bucket": "b9"}) == []
    finally:
        db.close()


def test_filtered_transaction_search_falls_back_for_non_exact_and_missing_index(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "fallback_filtered.npz")
    try:
        keys, vectors, payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        tx.put(keys[2], vectors[2], {"bucket": "b1", "n": 102, "meta": {"tags": ["t2"]}})
        query = np.asarray([0.0, 0.25, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0])
        overlay_keys, overlay_vectors, overlay_payloads = _overlay_state(db, tx)
        where = {"meta": {"tags": ["t3"]}}
        assert db.store.exact_payload_candidates(where) is None
        expected = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            query,
            100,
            predicate=compile_where(where),
        )
        found = tx.search(query, k=100, where=where)
        assert [(item.key, item.distance, item.payload) for item in found] == [
            (key, distance, payload) for distance, key, payload in expected
        ]
        assert tx._candidate_count(where) == len(expected)

        expected_b1 = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            query,
            100,
            predicate=compile_where({"bucket": "b1"}),
        )
        with monkeypatch.context() as missing_context:
            missing_context.setattr(
                db.store, "exact_payload_candidates", None
            )
            missing = tx.search(query, k=100, where={"bucket": "b1"})
        assert [(item.key, item.distance) for item in missing] == [
            (key, distance) for distance, key, _payload in expected_b1
        ]

        def broken(where_arg):
            raise RuntimeError("payload index unavailable")

        with monkeypatch.context() as broken_context:
            broken_context.setattr(
                db.store, "exact_payload_candidates", broken
            )
            fallback = tx.search(query, k=100, where={"bucket": "b1"})
        assert [(item.key, item.distance) for item in fallback] == [
            (key, distance) for distance, key, _payload in expected_b1
        ]
    finally:
        db.close()


def test_filtered_transaction_search_keeps_index_unloaded_and_uses_exact_rows_approx(
    tmp_path,
):
    unloaded = _open(tmp_path / "unloaded.npz")
    try:
        keys, vectors, payloads = _seed(unloaded)
        tx = unloaded.transaction()
        tx.put(keys[1], vectors[1], {"bucket": "b7", "n": 77, "meta": {"tags": ["x"]}})
        assert unloaded.store._payload_index is None
        overlay_keys, overlay_vectors, overlay_payloads = _overlay_state(unloaded, tx)
        where = {"bucket": "b7"}
        expected = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            np.zeros(8),
            10,
            predicate=compile_where(where),
        )
        found = tx.search(np.zeros(8), k=10, where=where)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in expected
        ]
        assert unloaded.store._payload_index is None
    finally:
        unloaded.close()

    approx = _open(tmp_path / "approx_filtered.npz", index="e8ivf")
    try:
        keys, vectors, payloads = _seed(approx)
        approx.flush()
        approx.build_payload_index()
        tx = approx.transaction()
        tx.put(
            keys[5],
            [0.0, 0.0, 0.75, 0.0, 0.0, 0.0, 0.0, 0.0],
            {"bucket": "b1", "n": 555, "meta": {"tags": ["approx"]}},
        )
        overlay_keys, overlay_vectors, overlay_payloads = _overlay_state(approx, tx)
        where = {"bucket": "b1"}
        query = np.asarray([0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0])
        expected = _exact_rows(
            overlay_keys,
            overlay_vectors,
            overlay_payloads,
            query,
            10,
            predicate=compile_where(where),
        )
        found = tx.search(query, k=10, where=where)
        assert [(item.key, item.distance) for item in found] == [
            (key, distance) for distance, key, _payload in expected
        ]
    finally:
        approx.close()
