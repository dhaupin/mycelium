"""T448-PERF-9HTKV: single-pass ordered replacement and transaction field hints."""

from __future__ import annotations

import numpy as np

from mycelium import MyceliumDB
from mycelium.payload_index import PayloadIndex


def _open_db(path):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _seed(db):
    keys = [f"k{index:02d}" for index in range(12)]
    payloads = [
        {
            "n": index % 4,
            "s": f"s{index % 3}",
            "flag": index % 2 == 0,
            "price": round(index * 0.5, 2),
        }
        for index in range(12)
    ]
    for key, payload in zip(keys, payloads):
        db.put(key, [1.0, 0.0, 0.0, 0.0], dict(payload))
    db.build_payload_index()
    return keys, payloads


def _index_digest(index):
    return (
        index.stats(),
        index._exists,
        index._values,
        index._ordered,
    )


def _assert_index_matches_rebuild(index, keys, payloads):
    rebuilt = PayloadIndex(keys, payloads)
    assert _index_digest(index) == _index_digest(rebuilt)


def test_ordered_delta_replacement_matches_rebuild():
    keys = [f"k{index:03d}" for index in range(80)]
    payloads = [
        {
            "n": index % 7,
            "s": f"s{index % 5}",
            "flag": index % 3 == 0,
            "extra": {"x": index % 2},
        }
        for index in range(80)
    ]
    payloads[0]["note"] = None
    payloads[1]["tags"] = [1, "x"]
    control = PayloadIndex(keys, payloads)
    batch = PayloadIndex(keys, payloads)
    rebuilt_payloads = [dict(payload) for payload in payloads]
    changes = []
    for position in range(0, 60, 2):
        key = keys[position]
        old = dict(rebuilt_payloads[position])
        new = dict(old)
        if position % 6 == 0:
            new["n"] = old["n"] + 10
            new["s"] = "moved"
            fields = ("n", "s")
        elif position % 6 == 2:
            new["tag"] = f"t{position % 4}"
            fields = ("tag",)
        elif position % 6 == 4:
            new.pop("n", None)
            new["flag"] = not old["flag"]
            fields = ("n", "flag")
        else:
            new["note"] = "changed"
            fields = ("note",)
        rebuilt_payloads[position] = new
        changes.append((key, old, new, fields))
        control.replace(key, old, new)
    # Same-value listed fields must not move entries.
    old = dict(rebuilt_payloads[4])
    changes.append((keys[4], old, dict(old), ("n", "s")))
    batch.replace_many_delta(changes)
    assert _index_digest(control) == _index_digest(batch)
    _assert_index_matches_rebuild(batch, keys, rebuilt_payloads)
    full = PayloadIndex(keys, payloads)
    full.replace_many((key, old, new) for key, old, new, _ in changes)
    assert _index_digest(full) == _index_digest(batch)


def test_ordered_delta_repeated_rounds_match_rebuild():
    import random

    rng = random.Random(448)
    keys = [f"k{index:03d}" for index in range(120)]
    payloads = [
        {
            "n": index % 9,
            "s": f"s{index % 4}",
            "flag": index % 2 == 0,
        }
        for index in range(120)
    ]
    index = PayloadIndex(keys, payloads)
    for round_number in range(8):
        changes = []
        for position in rng.sample(range(len(keys)), 30):
            old = dict(payloads[position])
            new = dict(old)
            choice = rng.randrange(4)
            if choice == 0:
                new["n"] = rng.randrange(15)
                fields = ("n",)
            elif choice == 1:
                new["s"] = f"s{rng.randrange(6)}"
                new["flag"] = not old["flag"]
                fields = ("s", "flag")
            elif choice == 2:
                if "extra" in new:
                    new.pop("extra")
                else:
                    new["extra"] = f"e{round_number % 3}"
                fields = ("extra",)
            else:
                new.pop("n", None)
                new["s"] = "z"
                fields = ("n", "s")
            payloads[position] = new
            changes.append((keys[position], old, new, fields))
        index.replace_many_delta(changes)
        _assert_index_matches_rebuild(index, keys, payloads)


def test_ordered_delta_keeps_tie_order_across_removal_and_addition():
    keys = ["a", "b", "c", "d", "e", "f"]
    payloads = [
        {"n": 1, "s": "x"},
        {"n": 1, "s": "y"},
        {"n": 2, "s": "x"},
        {"n": 2, "s": "y"},
        {"n": 3, "s": "x"},
        {"n": 3, "s": "y"},
    ]
    index = PayloadIndex(keys, payloads)
    updated = [dict(payload) for payload in payloads]
    changes = []
    swaps = {
        "a": {"n": 3, "s": "x"},
        "b": {"n": 2, "s": "y"},
        "c": {"n": 1, "s": "x"},
        "d": {"n": 3, "s": "y"},
    }
    for key, new in swaps.items():
        position = keys.index(key)
        old = updated[position]
        updated[position] = new
        changes.append((key, old, new, ("n", "s")))
    index.replace_many_delta(changes)
    _assert_index_matches_rebuild(index, keys, updated)
    assert index._ordered["n"]["number"] == [
        (1, "c"),
        (2, "b"),
        (3, "a"),
        (3, "d"),
        (3, "e"),
        (3, "f"),
    ]


def test_transaction_owned_hint_matches_rebuild_and_keeps_unchanged_postings(tmp_path):
    db = _open_db(tmp_path / "hint.npz")
    try:
        keys, payloads = _seed(db)
        final = [dict(payload) for payload in payloads]
        tx = db.transaction()
        for position, key in enumerate(keys):
            vector = np.array([1.0, 0.0, 0.0, 0.0])
            new_payload = dict(final[position])
            new_payload["price"] = round(new_payload["price"] + 1.0, 2)
            final[position] = new_payload
            tx._stage_owned(key, vector, new_payload, changed=("price",))
        tx.commit()
        assert db.store.payload_candidates({"s": "s0"}) is not None
        _assert_index_matches_rebuild(db.store._payload_index, keys, final)
        assert db.store._payload_index.lookup("s", "s0") == {"k00", "k03", "k06", "k09"}
        assert db.store._payload_index.lookup("flag", True) == {
            "k00", "k02", "k04", "k06", "k08", "k10"
        }
    finally:
        db.close()


def test_transaction_put_many_and_owned_many_accept_hints(tmp_path):
    db = _open_db(tmp_path / "hint_many.npz")
    try:
        keys, payloads = _seed(db)
        final = [dict(payload) for payload in payloads]
        tx = db.transaction()
        batch_keys = keys[:6]
        batch_payloads = []
        for position, key in enumerate(batch_keys):
            payload = dict(final[position])
            payload["price"] = round(payload["price"] + 2.0, 2)
            final[position] = payload
            batch_payloads.append(payload)
        tx.put_many(
            batch_keys,
            [[0.0, 1.0, 0.0, 0.0]] * len(batch_keys),
            batch_payloads,
            changed=("price",),
        )
        rows = []
        for position in range(6, 12):
            payload = dict(final[position])
            payload["price"] = round(payload["price"] + 3.0, 2)
            final[position] = payload
            rows.append((keys[position], np.array([0.0, 0.0, 1.0, 0.0]), payload))
        tx._stage_owned_many(rows, changed=("price",))
        tx.commit()
        _assert_index_matches_rebuild(db.store._payload_index, keys, final)
    finally:
        db.close()


def test_transaction_mixed_hinted_and_unhinted_rows_match_rebuild(tmp_path):
    db = _open_db(tmp_path / "mixed.npz")
    try:
        keys, payloads = _seed(db)
        final = [dict(payload) for payload in payloads]
        tx = db.transaction()
        hinted = dict(final[0])
        hinted["price"] = 99.0
        final[0] = hinted
        tx._stage_owned(keys[0], np.array([1.0, 0.0, 0.0, 0.0]), hinted, changed=("price",))
        unhinted = dict(final[1])
        unhinted["n"] = 9
        unhinted["s"] = "z"
        final[1] = unhinted
        tx._stage_owned(keys[1], np.array([0.0, 1.0, 0.0, 0.0]), unhinted)
        tx.commit()
        _assert_index_matches_rebuild(db.store._payload_index, keys, final)
    finally:
        db.close()


def test_transaction_savepoint_keeps_hint_and_put_clears_it(tmp_path):
    db = _open_db(tmp_path / "savepoint.npz")
    try:
        keys, payloads = _seed(db)
        final = [dict(payload) for payload in payloads]
        tx = db.transaction()
        first = dict(final[0])
        first["price"] = 11.0
        final[0] = first
        tx._stage_owned(keys[0], np.array([1.0, 0.0, 0.0, 0.0]), first, changed=("price",))
        tx.savepoint("s")
        second = dict(final[1])
        second["price"] = 22.0
        tx._stage_owned(keys[1], np.array([0.0, 1.0, 0.0, 0.0]), second, changed=("price",))
        tx.rollback_to_savepoint("s")
        # A later public put must drop the earlier hint, so its full diff runs.
        replaced = dict(final[2])
        replaced["n"] = 42
        replaced["s"] = "replaced"
        final[2] = replaced
        tx.put(keys[2], [0.0, 0.0, 1.0, 0.0], replaced)
        tx.commit()
        _assert_index_matches_rebuild(db.store._payload_index, keys, final)
    finally:
        db.close()


def test_transaction_hinted_put_with_delete_uses_full_index_diff(tmp_path):
    db = _open_db(tmp_path / "delete.npz")
    try:
        keys, payloads = _seed(db)
        final = [dict(payload) for payload in payloads]
        tx = db.transaction()
        tx.delete(keys[0])
        for position in range(1, 5):
            payload = dict(final[position])
            payload["price"] = round(payload["price"] + 4.0, 2)
            final[position] = payload
            tx._stage_owned(
                keys[position],
                np.array([1.0, 0.0, 0.0, 0.0]),
                payload,
                changed=("price",),
            )
        tx.commit()
        remaining = keys[1:]
        _assert_index_matches_rebuild(
            db.store._payload_index, remaining, final[1:]
        )
    finally:
        db.close()
