"""T461-PERF-4CAAA: small transaction scan pages avoid sorting every key."""

from __future__ import annotations

import numpy as np

from mycelium import MyceliumDB


def _open(path, *, dim=8):
    return MyceliumDB.open(
        path,
        dim=dim,
        index="flat",
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _seed(db, count=80):
    keys = [f"k{index:03d}" for index in range(count)]
    vectors = np.zeros((count, 8), dtype=np.float64)
    for index in range(count):
        vectors[index, index % 8] = float(index + 1)
    payloads = [
        {
            "tenant": f"t{index % 4}",
            "n": index,
            "s": f"s{index:03d}",
            "meta": {"tags": [f"tag-{index}"]},
        }
        for index in range(count)
    ]
    db.put_many(keys, vectors, payloads)
    db.build_payload_index()
    return keys, vectors, payloads


def _overlay(tx, keys):
    tx.put(
        keys[5],
        [9.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t9", "n": 1005, "s": "replaced", "meta": {"tags": ["r"]}},
    )
    tx.put(
        keys[11],
        [0.0, 9.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t1", "n": 1011, "s": "moved", "meta": {"tags": ["m"]}},
    )
    tx.delete(keys[2])
    tx.delete(keys[20])
    tx.put(
        "k999",
        [0.0, 0.0, 9.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t0", "n": 999, "s": "new", "meta": {"tags": ["n"]}},
    )
    tx.put(
        "k000",
        [0.0, 0.0, 0.0, 9.0, 0.0, 0.0, 0.0, 0.0],
        {"tenant": "t3", "n": 1000, "s": "front", "meta": {"tags": ["f"]}},
    )


def _page_view(page):
    return (
        [item.key for item in page.items],
        [item.payload for item in page.items],
        [
            item.vector.tolist() if item.vector is not None else None
            for item in page.items
        ],
        page.next_after,
        page.has_more,
    )


def _forced_scan(db, tx, monkeypatch, *, internal=True, **kwargs):
    with monkeypatch.context() as context:
        context.setattr(db.store, "_vector_matrix", None)
        if internal:
            return tx._scan_ref_page(**kwargs)
        return tx.scan(**kwargs)


def test_small_pages_and_cursor_combinations_match_full_fallback(tmp_path, monkeypatch):
    db = _open(tmp_path / "parity.npz")
    try:
        keys, _vectors, _payloads = _seed(db)
        tx = db.transaction()
        _overlay(tx, keys)
        cases = []
        for limit in (1, 2, 3, 7, 100):
            for reverse in (False, True):
                cases.extend(
                    [
                        {"where": None, "limit": limit, "reverse": reverse},
                        {
                            "where": None,
                            "limit": limit,
                            "reverse": reverse,
                            "after": "k030",
                        },
                        {
                            "where": None,
                            "limit": limit,
                            "reverse": reverse,
                            "before": "k030",
                        },
                        {
                            "where": None,
                            "limit": limit,
                            "reverse": reverse,
                            "prefix": "k0",
                            "start": "k010",
                            "end": "k070",
                        },
                        {
                            "where": {"tenant": "t1"},
                            "limit": limit,
                            "reverse": reverse,
                        },
                        {
                            "where": {"n": {"$gte": 10, "$lt": 60}},
                            "limit": limit,
                            "reverse": reverse,
                            "after": "k025",
                        },
                        {
                            "where": {"n": {"$in": [1, 5, 11, 17, 30, 55, 1011]}},
                            "limit": limit,
                            "reverse": reverse,
                            "before": "k050",
                        },
                        {
                            "where": {"n": 999999},
                            "limit": limit,
                            "reverse": reverse,
                        },
                    ]
                )
        for kwargs in cases:
            fast = tx._scan_ref_page(include_vectors=True, **kwargs)
            expected = _forced_scan(
                db,
                tx,
                monkeypatch,
                internal=True,
                include_vectors=True,
                **kwargs,
            )
            assert _page_view(fast) == _page_view(expected), kwargs
    finally:
        db.close()


def test_unfiltered_direct_slice_does_not_iterate_all_keys(tmp_path, monkeypatch):
    db = _open(tmp_path / "slice.npz")
    try:
        keys, _vectors, _payloads = _seed(db)
        tx = db.transaction()
        cached = db.store.ordered_keys()

        class GuardedList(list):
            def __iter__(self):
                raise AssertionError("unfiltered page iterated every live key")

            def sort(self, *args, **kwargs):
                raise AssertionError("unfiltered page sorted every live key")

            def __reversed__(self):
                raise AssertionError("unfiltered page reversed every live key")

        guarded = GuardedList(cached)
        monkeypatch.setattr(db.store, "ordered_keys", lambda reverse=False: guarded)
        for reverse in (False, True):
            page = tx._scan_ref_page(limit=3, reverse=reverse, include_vectors=True)
            assert len(page.items) == 3
            assert page.has_more is True
            expected = _forced_scan(
                db,
                tx,
                monkeypatch,
                internal=True,
                limit=3,
                reverse=reverse,
                include_vectors=True,
            )
            assert _page_view(page) == _page_view(expected)
    finally:
        db.close()


def test_filtered_small_page_uses_bounded_selection(tmp_path, monkeypatch):
    db = _open(tmp_path / "bounded.npz")
    try:
        keys, _vectors, _payloads = _seed(db, count=600)
        tx = db.transaction()
        _overlay(tx, keys)
        import mycelium.transactions as transactions_module

        original_nsmallest = transactions_module.heapq.nsmallest
        original_nlargest = transactions_module.heapq.nlargest
        calls = []

        def spy_nsmallest(count, iterable):
            calls.append(("smallest", count))
            return original_nsmallest(count, iterable)

        def spy_nlargest(count, iterable):
            calls.append(("largest", count))
            return original_nlargest(count, iterable)

        monkeypatch.setattr(transactions_module.heapq, "nsmallest", spy_nsmallest)
        monkeypatch.setattr(transactions_module.heapq, "nlargest", spy_nlargest)
        forward = tx._scan_ref_page(
            where={"n": {"$gte": 10, "$lt": 500}}, limit=3
        )
        reverse = tx._scan_ref_page(
            where={"n": {"$gte": 10, "$lt": 500}}, limit=3, reverse=True
        )
        assert calls == [("smallest", 4), ("largest", 4)]
        expected_forward = _forced_scan(
            db,
            tx,
            monkeypatch,
            internal=True,
            where={"n": {"$gte": 10, "$lt": 500}},
            limit=3,
        )
        expected_reverse = _forced_scan(
            db,
            tx,
            monkeypatch,
            internal=True,
            where={"n": {"$gte": 10, "$lt": 500}},
            limit=3,
            reverse=True,
        )
        assert _page_view(forward) == _page_view(expected_forward)
        assert _page_view(reverse) == _page_view(expected_reverse)
    finally:
        db.close()


def test_overlay_payload_and_vector_ownership_remain_exact(tmp_path):
    db = _open(tmp_path / "owned.npz")
    try:
        keys, _vectors, _payloads = _seed(db)
        tx = db.transaction()
        _overlay(tx, keys)
        public = tx.scan(where={"tenant": "t1"}, limit=4, include_vectors=True)
        internal = tx._scan_ref_page(
            where={"tenant": "t1"}, limit=4, include_vectors=True
        )
        assert [item.key for item in public.items] == [
            item.key for item in internal.items
        ]
        assert public.next_after == internal.next_after
        assert public.has_more == internal.has_more
        for public_item, internal_item in zip(public.items, internal.items):
            assert public_item.payload == internal_item.payload
            assert public_item.payload is not internal_item.payload
            assert public_item.vector is not internal_item.vector
            if public_item.key in tx._operations:
                assert internal_item.payload is tx._operations[public_item.key][2]
        for item in public.items:
            if item.payload.get("meta"):
                item.payload["meta"]["tags"].append("changed")
            item.vector[0] = -1.0
        for item in public.items:
            if item.key in tx._operations:
                assert "changed" not in tx._operations[item.key][2]["meta"]["tags"]
    finally:
        db.close()
