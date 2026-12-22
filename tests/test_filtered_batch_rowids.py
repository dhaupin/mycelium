import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where


EXACT_FILTERS = [
    {"bucket": 1},
    {"bucket": {"$eq": 1}},
    {"bucket": {"$ne": 1}},
    {"maybe": {"$ne": 3}},
    {"bucket": {"$in": [0, 2]}},
    {"bucket": {"$nin": [1]}},
    {"score": {"$gte": 50, "$lt": 150}},
    {"maybe": {"$exists": True}},
    {"maybe": {"$exists": False}},
    {"$and": [{"bucket": 1}, {"score": {"$gte": 100}}]},
    {"$or": [{"bucket": 0}, {"label": "x1"}]},
    {"$or": [{"bucket": 0}, {"bucket": 0}]},
    {"bucket": {"$ne": 1}, "score": {"$lt": 120}},
]


def _make_db(tmp_path, count=180, dim=8, build_index=True):
    rng = np.random.default_rng(17)
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"k{index:04d}" for index in range(count)]
    payloads = []
    for index in range(count):
        payload = {
            "bucket": index % 3,
            "score": index,
            "label": f"x{index % 4}",
            "flag": index % 2 == 0,
        }
        if index % 6 == 0:
            pass
        elif index % 6 == 1:
            payload["maybe"] = None
        else:
            payload["maybe"] = index % 7
        payloads.append(payload)
    db = MyceliumDB.open(
        tmp_path / "rowids.npz",
        dim=dim,
        index="flat",
        auto_flush=False,
        fsync=False,
        log=False,
    )
    db.put_many(keys, vectors, payloads)
    if build_index:
        db.store.build_payload_index()
    queries = rng.normal(size=(4, dim)).astype(np.float32)
    return db, keys, vectors, queries


def _result_rows(rows):
    return [
        [(match.key, match.distance, match.payload) for match in row]
        for row in rows
    ]


def _expected_ids(db, where):
    predicate = compile_where(where)
    return [
        index
        for index, key in enumerate(db.store._keys)
        if predicate(db.store._payload_ref(key))
    ]


def _compare_fast_and_forced_old(db, monkeypatch, queries, where, k=7):
    fast = db.search_batch(queries, k=k, where=where)
    fast_refs = db._search_batch_refs(queries, k=k, where=where)
    with monkeypatch.context() as patch:
        patch.setattr(db.store, "_exact_payload_row_ids", lambda where: None)
        old = db.search_batch(queries, k=k, where=where)
        old_refs = db._search_batch_refs(queries, k=k, where=where)
    assert _result_rows(fast) == _result_rows(old)
    assert _result_rows(fast_refs) == _result_rows(old_refs)
    assert len(fast) == len(queries)
    for row, expected_row in zip(fast, old):
        assert [match.key for match in row] == [match.key for match in expected_row]
        assert [match.distance for match in row] == [
            match.distance for match in expected_row
        ]
    return fast


@pytest.mark.parametrize("where", EXACT_FILTERS)
def test_exact_row_ids_and_batch_match_forced_key_set_path(
    tmp_path, monkeypatch, where
):
    db, keys, vectors, queries = _make_db(tmp_path)
    try:
        ids = db.store._exact_payload_row_ids(where)
        assert ids is not None
        assert ids.dtype == np.int64
        assert ids.tolist() == _expected_ids(db, where)
        assert len(ids) == len(set(ids.tolist()))
        rows = _compare_fast_and_forced_old(
            db, monkeypatch, queries, where, k=7
        )
        if rows and rows[0]:
            stored = db.store._payload_ref(rows[0][0].key)
            before = dict(stored)
            rows[0][0].payload["mutated"] = True
            assert db.store._payload_ref(rows[0][0].key) == before
    finally:
        db.close()


def test_filtered_batch_uses_row_ids_without_matching_keys(tmp_path, monkeypatch):
    db, keys, vectors, queries = _make_db(tmp_path)
    try:
        calls = []
        original = db.store._exact_payload_row_ids

        def spy(where):
            calls.append(where)
            return original(where)

        def fail_matching_keys(*args, **kwargs):
            raise AssertionError("row-id path called _matching_keys")

        monkeypatch.setattr(db.store, "_exact_payload_row_ids", spy)
        monkeypatch.setattr(db, "_matching_keys", fail_matching_keys)
        rows = db.search_batch(queries, k=5, where={"bucket": 1})
        refs = db._search_batch_refs(queries, k=5, where={"bucket": 1})
        assert calls == [{"bucket": 1}, {"bucket": 1}]
        assert _result_rows(rows) == _result_rows(refs)
        assert all(len(row) == 5 for row in rows)
    finally:
        db.close()


def test_lazy_index_build_uses_row_ids(tmp_path, monkeypatch):
    db, keys, vectors, queries = _make_db(tmp_path, build_index=False)
    try:
        assert db.payload_index_stats()["built"] is False
        monkeypatch.setattr(
            db,
            "_matching_keys",
            lambda *args, **kwargs: (_ for _ in ()).throw(
                AssertionError("row-id path fell back")
            ),
        )
        rows = db.search_batch(queries, k=5, where={"bucket": 2})
        assert db.payload_index_stats()["built"] is True
        assert len(rows) == len(queries)
        assert all(match.payload["bucket"] == 2 for row in rows for match in row)
    finally:
        db.close()


def test_unsupported_shapes_return_none_and_use_fallback(tmp_path, monkeypatch):
    db, keys, vectors, queries = _make_db(tmp_path)
    try:
        for where in (
            None,
            {"$and": []},
            {"$or": []},
            {"bucket": {"$gt": True}},
            {"bucket": {"$in": [{"nested": 1}]}},
            {"$or": [{"bucket": 1}, {"score": {"$gt": True}}]},
        ):
            if where is None:
                assert db.store._exact_payload_row_ids(where) is None
                continue
            try:
                compile_where(where)
            except Exception:
                continue
            assert db.store._exact_payload_row_ids(where) is None

        where = {"$or": [{"bucket": 1}, {"score": {"$gt": True}}]}
        called = []
        original = db._matching_keys

        def spy(where_arg, predicate):
            called.append(where_arg)
            return original(where_arg, predicate)

        monkeypatch.setattr(db, "_matching_keys", spy)
        rows = db.search_batch(queries, k=5, where=where)
        assert called == [where]
        assert len(rows) == len(queries)
    finally:
        db.close()


def test_row_ids_follow_mutations_and_reload(tmp_path, monkeypatch):
    path = tmp_path / "mutate.npz"
    rng = np.random.default_rng(31)
    dim = 8
    count = 150
    vectors = rng.normal(size=(count, dim)).astype(np.float32)
    keys = [f"k{index:04d}" for index in range(count)]
    payloads = [
        {"bucket": index % 5, "score": index, "label": f"x{index % 3}"}
        for index in range(count)
    ]
    queries = rng.normal(size=(3, dim)).astype(np.float32)
    db = MyceliumDB.open(
        path, dim=dim, index="flat", auto_flush=False, fsync=False, log=False
    )
    db.put_many(keys, vectors, payloads)
    db.store.build_payload_index()
    try:
        checks = [
            {"bucket": 1},
            {"bucket": {"$ne": 2}},
            {"score": {"$gte": 60, "$lt": 140}},
            {"$or": [{"bucket": 0}, {"bucket": 4}]},
        ]
        for where in checks:
            assert db.store._exact_payload_row_ids(where).tolist() == _expected_ids(
                db, where
            )
            _compare_fast_and_forced_old(db, monkeypatch, queries, where, k=6)

        db.put(
            "new-match",
            rng.normal(size=dim).astype(np.float32),
            {"bucket": 1, "score": 999, "label": "x9"},
        )
        db.put(
            "new-miss",
            rng.normal(size=dim).astype(np.float32),
            {"bucket": 3, "score": -1, "label": "x9"},
        )
        original_key = keys[0]
        original_vector = db.store._vector_ref(original_key).copy()
        if payloads[0].get("bucket") == 1:
            new_bucket = 2
        else:
            new_bucket = 1
        db.put(
            original_key,
            original_vector,
            {"bucket": new_bucket, "score": 1000, "label": "x0"},
        )
        db.delete(keys[1])
        db.delete_many([keys[2], keys[5], keys[7], keys[11]])
        for where in checks:
            assert db.store._exact_payload_row_ids(where).tolist() == _expected_ids(
                db, where
            )
            _compare_fast_and_forced_old(db, monkeypatch, queries, where, k=6)

        db.flush()
        db.close()
        db = MyceliumDB.open(
            path, dim=dim, index="flat", auto_flush=False, fsync=False, log=False
        )
        for where in checks:
            ids = db.store._exact_payload_row_ids(where)
            assert ids is not None
            assert ids.tolist() == _expected_ids(db, where)
            _compare_fast_and_forced_old(db, monkeypatch, queries, where, k=6)
    finally:
        db.close()


def test_nearest_batch_keys_public_api_still_works(tmp_path):
    db, keys, vectors, queries = _make_db(tmp_path)
    try:
        selected = {keys[index] for index in range(0, len(keys), 4)}
        public = db.store.nearest_batch_keys(queries, 4, selected)
        refs = db.store._nearest_batch_keys_refs(
            queries, 4, selected, unique_keys=False
        )
        assert _result_rows(public) == _result_rows(refs)
        assert all(
            match.key in selected for row in public for match in row
        )
    finally:
        db.close()
