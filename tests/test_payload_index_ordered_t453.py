"""T453-PERF-X9GND: deferred ordered deltas for sparse payload-index writes."""

from __future__ import annotations

import random

import pytest

from mycelium.payload_index import PayloadIndex, ordered_extreme


def _state(index):
    return (
        index.stats(),
        index._exists,
        index._values,
        index._ordered,
    )


def _rebuild_from(payloads):
    keys = list(payloads)
    return PayloadIndex(keys, [payloads[key] for key in keys])


def test_many_batches_coalesce_to_rebuild_and_sequential_control():
    rng = random.Random(453)
    keys = [f"k{index:03d}" for index in range(80)]
    current = {
        key: {
            "n": index % 11,
            "s": f"s{index % 5}",
            "price": round(index * 0.25, 2),
            "tag": "start" if index % 7 == 0 else None,
        }
        for index, key in enumerate(keys)
    }
    live = PayloadIndex(keys, [current[key] for key in keys])
    control = PayloadIndex(keys, [current[key] for key in keys])
    for round_number in range(8):
        changes = []
        for key in rng.sample(keys, 25):
            old = dict(current[key])
            new = dict(old)
            fields = []
            choice = round_number % 4
            if choice == 0:
                new["price"] = round(old["price"] + rng.randrange(1, 4) * 0.5, 2)
                fields.append("price")
            elif choice == 1:
                new["n"] = (old["n"] + rng.randrange(1, 5)) % 13
                fields.append("n")
            elif choice == 2:
                new["s"] = f"s{rng.randrange(6)}"
                fields.append("s")
            else:
                if old.get("tag") is None:
                    new["tag"] = f"t{round_number % 3}"
                else:
                    new.pop("tag", None)
                fields.append("tag")
            current[key] = new
            changes.append((key, old, new, tuple(fields)))
        live.replace_many_delta(changes)
        for key, old, new, fields in changes:
            control.replace(key, old, new)
    assert _state(live) == _state(control)
    assert _state(live) == _state(_rebuild_from(current))


def test_same_key_multiple_batches_coalesce_to_final_value():
    keys = ["a", "b", "c"]
    payloads = [
        {"price": 1.0, "kind": "number"},
        {"price": 2.0, "kind": "number"},
        {"price": 3.0, "kind": "number"},
    ]
    live = PayloadIndex(keys, [dict(payload) for payload in payloads])
    current = [dict(payload) for payload in payloads]
    batches = [
        ("a", {"price": 1.0, "kind": "number"}, {"price": 10.0, "kind": "number"}),
        ("a", {"price": 10.0, "kind": "number"}, {"price": 20.0, "kind": "number"}),
        ("b", {"price": 2.0, "kind": "number"}, {"price": 2.0, "kind": "string"}),
        ("b", {"price": 2.0, "kind": "string"}, {"price": 2.0, "kind": "number"}),
        ("c", {"price": 3.0, "kind": "number"}, {"price": 30.0, "kind": "number"}),
        ("c", {"price": 30.0, "kind": "number"}, {"price": 3.0, "kind": "number"}),
    ]
    for key, old, new in batches:
        live.replace_many_delta([(key, old, new, ("price", "kind"))])
        index = keys.index(key)
        current[index] = new
        # No mid-batch read here: several pending deltas must coalesce.
    rebuilt = _rebuild_from({key: payload for key, payload in zip(keys, current)})
    assert _state(live) == _state(rebuilt)
    assert live._ordered["price"]["number"] == [
        (2.0, "b"),
        (3.0, "c"),
        (20.0, "a"),
    ]


def test_add_then_remove_before_read_cancels_pending_entry():
    live = PayloadIndex(["a"], [{"n": 1}])
    live.replace_many_delta(
        [("a", {"n": 1}, {"n": 1, "note": "x"}, ("note",))]
    )
    live.replace_many_delta(
        [("a", {"n": 1, "note": "x"}, {"n": 1}, ("note",))]
    )
    assert "note" not in live._ordered
    assert live._ordered == PayloadIndex(["a"], [{"n": 1}])._ordered


def test_missing_ordered_view_still_raises_on_removal():
    live = PayloadIndex(["a"], [{"n": 1}])
    with pytest.raises(KeyError):
        live.replace_many_delta(
            [("a", {"n": 1, "ghost": 1}, {"n": 1}, ("ghost",))]
        )


def test_single_and_bulk_operations_materialize_pending_deltas_first():
    payloads = [{"n": index, "s": f"s{index % 3}"} for index in range(30)]
    keys = [f"k{index:02d}" for index in range(30)]
    live = PayloadIndex(keys, [dict(payload) for payload in payloads])
    current = [dict(payload) for payload in payloads]
    live.replace_many_delta(
        [
            (
                key,
                old,
                {**old, "n": old["n"] + 100},
                ("n",),
            )
            for key, old in zip(keys[:10], current[:10])
        ]
    )
    for index in range(10):
        current[index] = {**current[index], "n": current[index]["n"] + 100}
    # A single replace after a pending batch must see the pending state.
    live.replace("k00", current[0], {**current[0], "n": 7})
    current[0] = {**current[0], "n": 7}
    # A bulk remove must see the pending state too.
    live.remove_many([(keys[1], current[1])])
    assert _state(live) == _state(
        _rebuild_from({key: payload for key, payload in zip(keys, current) if key != "k01"})
    )


def test_read_helpers_and_ordered_extreme_see_pending_deltas():
    keys = [f"k{index}" for index in range(20)]
    payloads = [{"n": index, "s": f"s{index}"} for index in range(20)]
    live = PayloadIndex(keys, [dict(payload) for payload in payloads])
    live.replace_many_delta(
        [
            (keys[0], payloads[0], {"n": 100, "s": "s0"}, ("n",)),
            (keys[1], payloads[1], {"n": -5, "s": "s1"}, ("n",)),
        ]
    )
    entries = live._ordered["n"]["number"]
    assert live.ordered_bounds("n", "$gte", 100) == (19, 20)
    assert entries[0] == (-5, "k1")
    assert entries[-1] == (100, "k0")
    assert live.ordered("n", "$gte", 100) == {"k0"}
    assert ordered_extreme(live, "n", highest=True) == 100
    assert ordered_extreme(live, "n", highest=False) == -5
    payloads[0]["n"] = 100
    payloads[1]["n"] = -5
    assert live._ordered == _rebuild_from(
        {key: payload for key, payload in zip(keys, payloads)}
    )._ordered
