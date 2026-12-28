"""T462-PERF-56D3A: compound exact payload counts without key sets."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium.filters import compile_where
from mycelium.payload_index import (
    PayloadIndex,
    exact_candidate_count,
    exact_candidate_count_in_range,
    exact_candidate_keys,
)


def _rows():
    keys = []
    payloads = []
    for index in range(120):
        key = f"k{index:04d}"
        keys.append(key)
        if index % 17 == 0:
            continue  # missing every field
        payload = {
            "tenant": f"t{index % 5}",
            "n": index % 20,
            "price": round(index * 0.25, 2),
            "flag": bool(index % 2),
        }
        if index % 11 == 0:
            payload["n"] = None
        if index % 13 == 0:
            payload["mixed"] = index % 7
        elif index % 13 == 1:
            payload["mixed"] = f"s{index % 7}"
        if index % 3 == 0:
            payload["score"] = 1
        else:
            payload["score"] = 1.0
        payloads.append((key, payload))
    full_payloads = [None] * len(keys)
    for key, payload in payloads:
        full_payloads[int(key[1:])] = payload
    return keys, full_payloads


def _expected(where, keys, payloads, low=None, high=None):
    exact = exact_candidate_keys(where, PayloadIndex(keys, payloads))
    assert exact is not None
    return sum(
        1
        for key in exact
        if (low is None or key >= low) and (high is None or key < high)
    )


SHAPES = [
    {"tenant": "t2", "n": {"$gte": 5, "$lt": 12}},
    {"tenant": {"$eq": "t2"}, "n": {"$gte": 5, "$lt": 12}},
    {
        "$and": [
            {"tenant": "t2"},
            {"n": {"$gte": 5}},
            {"n": {"$lt": 12}},
        ]
    },
    {"$and": [{"$and": [{"tenant": "t2"}]}, {"n": {"$gte": 5, "$lt": 12}}]},
    {"tenant": "t2", "n": 7},
    {"tenant": "t2", "flag": True},
    {"tenant": "t2", "score": 1},  # int and float share canonical equality
    {"tenant": "t2", "n": None},
    {"missing": 1, "n": {"$gte": 0}},
    {"tenant": "t2", "missing": {"$gte": 0}},
    {"tenant": "t2", "mixed": {"$gte": 2, "$lt": 5}},
    {"tenant": "t2", "mixed": {"$gte": "s2", "$lt": "s5"}},
    {"tenant": "t2", "mixed": {"$gte": 2, "$lt": "s5"}},
]


@pytest.mark.parametrize("where", SHAPES)
def test_compound_exact_count_matches_candidate_keys(where):
    keys, payloads = _rows()
    index = PayloadIndex(keys, payloads)
    expected = _expected(where, keys, payloads)
    assert exact_candidate_count(where, index) == expected
    assert exact_candidate_count(where, index) == expected
    for low, high in [("k0010", "k0100"), ("k0000", "k0060")]:
        # Bounded compound counts may use the exact key-range fallback.
        counted = exact_candidate_count_in_range(where, index, low, high)
        assert counted in (None, _expected(where, keys, payloads, low, high))


def test_same_field_conflict_and_duplicate_equality_are_exact():
    keys, payloads = _rows()
    index = PayloadIndex(keys, payloads)
    assert (
        exact_candidate_count(
            {"tenant": "t2", "n": {"$eq": 3}},
            index,
        )
        == _expected({"tenant": "t2", "n": {"$eq": 3}}, keys, payloads)
    )
    conflict = {"$and": [{"tenant": "t2"}, {"tenant": "t3"}]}
    assert exact_candidate_count(conflict, index) in (None, 0)
    duplicate = {"$and": [{"tenant": "t2"}, {"tenant": "t2"}]}
    assert exact_candidate_count(duplicate, index) in (
        None,
        _expected(duplicate, keys, payloads),
    )
    assert exact_candidate_count({"n": {"$eq": 3}, "tenant": "t2"}, index) == (
        _expected({"n": {"$eq": 3}, "tenant": "t2"}, keys, payloads)
    )


def test_unsupported_compound_shapes_keep_fallback():
    keys, payloads = _rows()
    index = PayloadIndex(keys, payloads)
    for where in (
        {"tenant": "t2", "n": {"$gte": 5}, "price": {"$gte": 1}},
        {"tenant": "t2", "n": {"$in": [1, 2, 3]}},
        {"tenant": "t2", "n": {"$ne": 7}},
        {"tenant": "t2", "n": {"$exists": True}},
        {"$or": [{"tenant": "t2"}, {"n": 7}]},
    ):
        assert exact_candidate_count(where, index) is None
        assert exact_candidate_count_in_range(where, index, None, None) is None


def test_compound_count_for_missing_and_mixed_kinds_matches_predicate():
    keys, payloads = _rows()
    index = PayloadIndex(keys, payloads)
    for where in SHAPES:
        predicate = compile_where(where)
        expected = sum(
            1 for payload in payloads if payload is not None and predicate(payload)
        )
        # Every shape reaches the exact index count, including missing fields.
        assert exact_candidate_count(where, index) == expected


def _payload_rows():
    rows = []
    for index in range(300):
        if index % 19 == 0:
            continue
        rows.append(
            (
                f"r{index:04d}",
                {
                    "tenant": f"t{index % 10}",
                    "n": index % 100,
                    "score": index % 7,
                },
            )
        )
    return rows


def test_mycelium_db_count_uses_compound_fast_path(tmp_path, monkeypatch):
    rows = _payload_rows()
    db = MyceliumDB.open(
        tmp_path / "count.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        for key, payload in rows:
            db.put(key, [0.0, 0.0], payload)
        db.build_payload_index()
        where = {"tenant": "t7", "n": {"$gte": 30, "$lt": 70}}
        expected = sum(
            1
            for _key, payload in rows
            if payload["tenant"] == "t7" and 30 <= payload["n"] < 70
        )
        assert db.count(where=where) == expected
        assert db.count(where=where, start="r0050", end="r0250") == sum(
            1
            for key, payload in rows
            if "r0050" <= key < "r0250"
            and payload["tenant"] == "t7"
            and 30 <= payload["n"] < 70
        )
        original = db.store.payload_exact_count
        calls = []

        def spy(filter_where):
            calls.append(filter_where)
            return original(filter_where)

        monkeypatch.setattr(db.store, "payload_exact_count", spy)
        assert db.count(where=where) == expected
        assert calls == [where]
        # Repeat the same filter and verify the one-entry cache stays live.
        assert db.count(where=where) == expected
        assert calls == [where, where]
        assert db.count(where=where, start="r0050", end="r0250") == sum(
            1
            for key, payload in rows
            if "r0050" <= key < "r0250"
            and payload["tenant"] == "t7"
            and 30 <= payload["n"] < 70
        )
        # A write changes the store revision and must drop the cached count.
        db.put("r9999", [0.0, 0.0], {"tenant": "t7", "n": 40, "score": 1})
        assert db.count(where=where) == expected + 1
        # Mutating the same filter dict must also miss the cache.
        assert db.count(where=where) == expected + 1
        where["tenant"] = "t8"
        expected_t8 = sum(
            1
            for key, payload in rows + [("r9999", {"tenant": "t7", "n": 40})]
            if payload["tenant"] == "t8" and 30 <= payload["n"] < 70
        )
        assert db.count(where=where) == expected_t8
    finally:
        db.close()


def test_sql_count_uses_compound_fast_path(tmp_path, monkeypatch):
    from mycelium_ext.connectors import get_connector

    session = get_connector("embedded").connect(tmp_path / "sql.npz", dim=2)
    try:
        session.execute(
            "CREATE TABLE docs (id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, "
            "n INTEGER NOT NULL)"
        )
        for start in range(0, 300, 50):
            values = ", ".join(
                f"({index}, 't{index % 10}', {index % 100})"
                for index in range(start, start + 50)
            )
            session.execute("INSERT INTO docs (id, tenant, n) VALUES " + values)
        session.execute("CREATE INDEX docs_n_idx ON docs (n)")
        sql = "SELECT count(*) FROM docs WHERE tenant = 't7' AND n >= 30 AND n < 70"
        expected = sum(
            1 for index in range(300) if index % 10 == 7 and 30 <= index % 100 < 70
        )
        assert session.query(sql).rows == ((expected,),)
        original = session.db.store.payload_exact_count
        calls = []

        def spy(filter_where):
            calls.append(filter_where)
            return original(filter_where)

        monkeypatch.setattr(session.db.store, "payload_exact_count", spy)
        assert session.query(sql).rows == ((expected,),)
        assert calls, "SQL COUNT(*) did not use payload_exact_count"
        session.execute(
            "INSERT INTO docs (id, tenant, n) VALUES (999, 't7', 40)"
        )
        assert session.query(sql).rows == ((expected + 1,),)
        session.execute("DELETE FROM docs WHERE id = 999")
        assert session.query(sql).rows == ((expected,),)
    finally:
        session.close()


def test_store_compound_count_matches_forced_fallback_for_mixed_payloads(
    tmp_path, monkeypatch
):
    from mycelium.store import kv as kv_module

    rows = []
    for index in range(180):
        payload = {"tenant": f"t{index % 4}", "score": index % 9}
        if index % 14 == 0:
            payload["n"] = True
        elif index % 14 == 1:
            payload["n"] = "text"
        elif index % 14 == 2:
            payload["n"] = None
        elif index % 14 != 3:
            payload["n"] = index % 30
            if index % 5 == 0:
                payload["n"] = float(payload["n"])
        rows.append((f"m{index:04d}", payload))
    db = MyceliumDB.open(
        tmp_path / "mixed.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        for key, payload in rows:
            db.put(key, [0.0, 0.0], payload)
        db.build_payload_index()
        filters = [
            {"tenant": "t1", "n": {"$gte": 5, "$lt": 20}},
            {"tenant": "t1", "n": {"$gt": 5, "$lte": 20}},
            {"$and": [{"tenant": "t1"}, {"n": {"$gte": 5}}, {"n": {"$lt": 20}}]},
            {"tenant": "t1", "score": 3, "n": {"$gte": 5, "$lt": 20}},
            {"tenant": "t1", "n": 5},
            {"tenant": "t1", "n": 5.0},
            {"tenant": "t1", "missing": {"$gte": 0}},
            {"tenant": "t1", "missing": 1},
        ]
        bounds = [None, ("m0020", "m0150"), (",m0150", None), (None, "m0040")]
        fast = {}
        for where in filters:
            for bound in bounds:
                kwargs = {}
                if bound is not None:
                    kwargs = {
                        "start": bound[0] if bound[0] is not None else None,
                        "end": bound[1] if bound[1] is not None else None,
                    }
                db.store._exact_count_cache = None
                fast[(repr(where), bound)] = db.count(where=where, **kwargs)
        monkeypatch.setattr(kv_module, "_compound_payload_count", lambda *a, **k: None)
        monkeypatch.setattr(kv_module, "exact_candidate_count", lambda *a, **k: None)
        monkeypatch.setattr(
            kv_module, "exact_candidate_count_in_range", lambda *a, **k: None
        )
        for where in filters:
            for bound in bounds:
                kwargs = {}
                if bound is not None:
                    kwargs = {
                        "start": bound[0] if bound[0] is not None else None,
                        "end": bound[1] if bound[1] is not None else None,
                    }
                db.store._exact_count_cache = None
                slow = db.count(where=where, **kwargs)
                assert slow == fast[(repr(where), bound)], (where, bound)
        assert any(value > 0 for value in fast.values())
    finally:
        db.close()
