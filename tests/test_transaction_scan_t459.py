"""T459-PERF-3A8K7: transaction filtered scans use exact base candidates."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium.transactions import Transaction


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


def _seed(db, count=36):
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = np.zeros((count, 8), dtype=np.float64)
    for index in range(count):
        vectors[index, index % 8] = float(index + 1)
    payloads = [
        {
            "tenant": f"t{index % 3}",
            "n": index,
            "s": f"s{index:02d}",
            "meta": {"tags": [f"tag-{index}"]},
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    return keys, vectors, payloads


def _with_overlay(db, tx, keys, vectors):
    tx.put(
        keys[3],
        [9.0, 9.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t9", "n": 103, "s": "staged", "meta": {"tags": ["staged"]}},
    )
    tx.put(
        keys[6],
        [8.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t1", "n": 106, "s": "staged", "meta": {"tags": ["moved"]}},
    )
    tx.delete(keys[1])
    tx.delete(keys[2])
    tx.put(
        "k999",
        [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 7.0],
        {"tenant": "t1", "n": 9, "s": "new", "meta": {"tags": ["new"]}},
    )
    tx.put(
        "k998",
        [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 7.0, 0.0],
        {"tenant": "t2", "n": 999, "s": "other", "meta": {"tags": ["other"]}},
    )


def _forced_scan(db, tx, monkeypatch, *, internal=False, **kwargs):
    """Run the same transaction scan through the old full-row fallback."""
    with monkeypatch.context() as context:
        context.setattr(db.store, "_vector_matrix", None)
        if internal:
            return tx._scan_ref_page(**kwargs)
        return tx.scan(**kwargs)


def _page_view(page):
    return (
        [item.key for item in page.items],
        [item.payload for item in page.items],
        [item.vector.tolist() if item.vector is not None else None for item in page.items],
        page.next_after,
        page.has_more,
    )


def test_filtered_transaction_scan_uses_exact_candidates_without_full_scan(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "indexed.npz")
    try:
        keys, vectors, _payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        _with_overlay(db, tx, keys, vectors)

        refs_calls = []
        original_refs = tx._records_refs

        def counting_refs(*args, **kwargs):
            refs_calls.append(1)
            return original_refs(*args, **kwargs)

        tx._records_refs = counting_refs
        filters = (
            {"tenant": "t1"},
            {"n": {"$gte": 10, "$lt": 20}},
            {"n": {"$in": [1, 2, 9, 106]}},
            {"$or": [{"tenant": "t1"}, {"n": {"$lt": 5}}]},
            {"$and": [{"tenant": "t9"}, {"n": {"$gte": 100}}]},
            {"tenant": {"$exists": True}},
        )
        original = db.store.exact_payload_candidates
        for where in filters:
            assert original(where) is not None
            calls = []

            def spy(where_arg, _original=original, _calls=calls):
                _calls.append(where_arg)
                return _original(where_arg)

            monkeypatch.setattr(db.store, "exact_payload_candidates", spy)
            fast = tx._scan_ref_page(where=where, limit=100)
            assert calls, f"filtered scan did not ask exact index for {where}"
            assert not refs_calls, f"fast scan used the full row fallback for {where}"
            monkeypatch.setattr(db.store, "exact_payload_candidates", original)
            expected = _forced_scan(
                db,
                tx,
                monkeypatch,
                internal=True,
                where=where,
                limit=100,
            )
            assert refs_calls, "forced scan did not use the full row fallback"
            refs_calls.clear()
            assert _page_view(fast) == _page_view(expected)
    finally:
        db.close()


def test_transaction_scan_keeps_cursors_prefix_reverse_and_pages_identical(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "cursors.npz")
    try:
        keys, vectors, _payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        _with_overlay(db, tx, keys, vectors)
        cases = (
            {"where": {"n": {"$gte": 5}}, "limit": 4},
            {"where": {"n": {"$gte": 5}}, "limit": 4, "after": "k015"},
            {"where": {"n": {"$gte": 5}}, "limit": 4, "before": "k015"},
            {"where": {"n": {"$gte": 5}}, "limit": 4, "reverse": True},
            {
                "where": {"n": {"$gte": 5}},
                "limit": 4,
                "reverse": True,
                "after": "k015",
            },
            {"where": {"tenant": "t1"}, "limit": 3, "prefix": "k0"},
            {"where": {"tenant": "t1"}, "limit": 3, "start": "k006", "end": "k020"},
            {"where": None, "limit": 5},
            {"where": None, "limit": 5, "reverse": True, "after": "k030"},
            {"where": None, "limit": 5, "prefix": "k99"},
            {"where": {"n": 999999}, "limit": 5},
        )
        for kwargs in cases:
            fast = tx._scan_ref_page(**kwargs)
            expected = _forced_scan(
                db, tx, monkeypatch, internal=True, **kwargs
            )
            assert _page_view(fast) == _page_view(expected), kwargs

        # Walk every page through next_after in both directions and compare the
        # full key order with a single large fallback page.
        for reverse in (False, True):
            fast_keys = []
            after = None
            while True:
                page = tx._scan_ref_page(
                    where={"tenant": "t1"},
                    limit=3,
                    reverse=reverse,
                    after=after,
                )
                fast_keys.extend(item.key for item in page.items)
                if not page.has_more:
                    break
                after = page.next_after
            expected_page = _forced_scan(
                db,
                tx,
                monkeypatch,
                internal=True,
                where={"tenant": "t1"},
                limit=1000,
                reverse=reverse,
            )
            assert fast_keys == [item.key for item in expected_page.items]
    finally:
        db.close()


def test_transaction_scan_owned_payloads_and_refs_match_overlay(tmp_path):
    db = _open(tmp_path / "owned.npz")
    try:
        keys, vectors, _payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        _with_overlay(db, tx, keys, vectors)
        public = tx.scan(where={"tenant": "t1"}, limit=20, include_vectors=True)
        internal = tx._scan_ref_page(
            where={"tenant": "t1"}, limit=20, include_vectors=True
        )
        assert [item.key for item in public.items] == [
            item.key for item in internal.items
        ]
        for public_item, internal_item in zip(public.items, internal.items):
            assert public_item.payload == internal_item.payload
            assert public_item.payload is not internal_item.payload
            assert public_item.vector is not internal_item.vector
            expected = db.store.exact_payload_candidates({"tenant": "t1"})
            if public_item.key in tx._operations:
                assert internal_item.payload is tx._operations[public_item.key][2]
            elif public_item.key in expected:
                index = db.store._key_to_id[public_item.key]
                assert internal_item.payload is db.store._payloads[index]
            if public_item.payload.get("meta"):
                public_item.payload["meta"]["tags"].append("changed")
                public_item.vector[0] = -1.0
        for item in public.items:
            if item.key in tx._operations:
                assert "changed" not in tx._operations[item.key][2]["meta"]["tags"]
            else:
                index = db.store._key_to_id[item.key]
                assert "changed" not in db.store._payloads[index]["meta"]["tags"]
        public_again = tx.scan(where={"tenant": "t1"}, limit=20, include_vectors=True)
        assert [item.payload for item in public_again.items] == [
            item.payload for item in internal.items
        ]
    finally:
        db.close()


def test_transaction_scan_falls_back_when_index_is_missing_or_not_exact(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "fallback.npz")
    try:
        keys, vectors, _payloads = _seed(db)
        db.build_payload_index()
        tx = db.transaction()
        _with_overlay(db, tx, keys, vectors)

        # A non-exact filter keeps the exact payload scan fallback.
        where = {"meta": {"tags": ["tag-5"]}}
        assert db.store.exact_payload_candidates(where) is None
        fast = tx._scan_ref_page(where=where, limit=10)
        forced = _forced_scan(
            db, tx, monkeypatch, internal=True, where=where, limit=10
        )
        assert _page_view(fast) == _page_view(forced)

        # A missing or raising index API also falls back without failing.
        with monkeypatch.context() as context:
            context.setattr(db.store, "exact_payload_candidates", None)
            missing = tx._scan_ref_page(where={"tenant": "t1"}, limit=10)
        assert _page_view(missing) == _page_view(
            _forced_scan(
                db, tx, monkeypatch, internal=True, where={"tenant": "t1"}, limit=10
            )
        )

        def broken(where_arg):
            raise RuntimeError("payload index unavailable")

        with monkeypatch.context() as context:
            context.setattr(db.store, "exact_payload_candidates", broken)
            raising = tx._scan_ref_page(where={"tenant": "t1"}, limit=10)
        assert _page_view(raising) == _page_view(
            _forced_scan(
                db, tx, monkeypatch, internal=True, where={"tenant": "t1"}, limit=10
            )
        )

        # An unloaded index is not built by a transaction scan.
        unloaded = _open(tmp_path / "unloaded.npz")
        try:
            ukeys, uvectors, _ = _seed(unloaded)
            utx = unloaded.transaction()
            _with_overlay(unloaded, utx, ukeys, uvectors)
            assert unloaded.store._payload_index is None
            page = utx._scan_ref_page(where={"tenant": "t1"}, limit=10)
            assert unloaded.store._payload_index is None
            assert _page_view(page) == _page_view(
                _forced_scan(
                    unloaded,
                    utx,
                    monkeypatch,
                    internal=True,
                    where={"tenant": "t1"},
                    limit=10,
                )
            )
        finally:
            unloaded.close()
    finally:
        db.close()


def test_transaction_scan_skips_tombstoned_rows_and_keeps_index_fast_path(
    tmp_path, monkeypatch
):
    db = _open(tmp_path / "tombstones.npz")
    try:
        keys, _vectors, _payloads = _seed(db, count=60)
        db.build_payload_index()
        db.delete(keys[5])
        db.delete(keys[17])
        assert db.store._tombstones
        tx = db.transaction()
        tx.put(keys[17], [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0],
               {"tenant": "t1", "n": 17, "s": "reborn", "meta": {"tags": ["r"]}})

        refs_calls = []
        original_refs = tx._records_refs

        def counting_refs(*args, **kwargs):
            refs_calls.append(1)
            return original_refs(*args, **kwargs)

        tx._records_refs = counting_refs
        fast = tx._scan_ref_page(
            where={"tenant": "t1"}, limit=100, include_vectors=True
        )
        assert not refs_calls, "fast scan used the full row fallback"
        assert keys[5] not in [item.key for item in fast.items]
        assert keys[17] in [item.key for item in fast.items]
        expected = _forced_scan(
            db,
            tx,
            monkeypatch,
            internal=True,
            where={"tenant": "t1"},
            limit=100,
            include_vectors=True,
        )
        assert _page_view(fast) == _page_view(expected)
    finally:
        db.close()


def test_transaction_scan_filter_and_fallback_validation(tmp_path):
    db = _open(tmp_path / "validation.npz")
    try:
        _keys, _vectors, _payloads = _seed(db)
        tx = db.transaction()
        with pytest.raises(ValueError, match="limit"):
            tx.scan(limit=0)
        with pytest.raises(ValueError, match="prefix"):
            tx.scan(prefix=1)
        with pytest.raises(ValueError):
            tx.scan(where={"n": {"$bogus": 1}})
    finally:
        db.close()
