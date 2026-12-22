"""replace_many equals per-row replace, and a bulk update is one index merge."""

from mycelium.payload_index import PayloadIndex


def _pairs(rows):
    return [
        (f"k{index:04d}", {"level": index % 10, "tag": "t%d" % (index % 3)})
        for index in range(rows)
    ]


def _index(pairs):
    return PayloadIndex([key for key, _ in pairs], [payload for _, payload in pairs])


def test_replace_many_matches_per_row_replace():
    original = _pairs(400)
    control = _index(original)
    batch = _index(original)
    changes = [
        (key, payload, {"level": 41, "tag": payload["tag"]})
        for key, payload in original
        if payload["level"] < 5
    ]
    for key, old, new in changes:
        control.replace(key, old, new)
    batch.replace_many(changes)

    assert control.ordered("level", "==", 41) == batch.ordered("level", "==", 41)
    assert control.lookup("tag", "t1") == batch.lookup("tag", "t1")
    assert control.lookup("level", 41) == batch.lookup("level", 41)
    assert control.stats() == batch.stats()


def test_replace_many_refuses_unknown_keys():
    index = PayloadIndex(["a"], [{"n": 1}])
    try:
        index.replace_many([("missing", {"n": 1}, {"n": 2})])
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError")


def test_replace_many_handles_added_and_removed_fields():
    original = [("a", {"x": 1, "y": "s"}), ("b", {"x": 2})]
    control = _index(original)
    batch = _index(original)
    changes = [
        ("a", {"x": 1, "y": "s"}, {"x": 1, "z": 5}),
        ("b", {"x": 2}, {"x": 3, "y": "t"}),
    ]
    for key, old, new in changes:
        control.replace(key, old, new)
    batch.replace_many(changes)
    assert control.lookup("y", "s") == batch.lookup("y", "s") == set()
    assert control.lookup("z", 5) == batch.lookup("z", 5) == {"a"}
    assert control.lookup("y", "t") == batch.lookup("y", "t") == {"b"}
    assert control.stats() == batch.stats()


def test_replace_many_keeps_unchanged_field_postings():
    original = [("a", {"level": 1, "faction": "human"}), ("b", {"level": 2, "faction": "human"})]
    batch = _index(original)
    before = batch.lookup("faction", "human")
    batch.replace_many([("a", {"level": 1, "faction": "human"}, {"level": 9, "faction": "human"})])
    assert batch.lookup("faction", "human") == before == {"a", "b"}
    assert batch.lookup("level", 9) == {"a"}


def test_replace_many_delta_matches_a_rebuild():
    original = _pairs(300)
    control = _index(original)
    live = _index(original)
    changes = [
        (key, payload, {"level": payload["level"] + 1, "tag": payload["tag"]},
         ("level", "tag"))
        for key, payload in original
    ]
    for key, old, new, _fields in changes:
        control.replace(key, old, new)
    live.replace_many_delta(changes)

    assert control.stats() == live.stats()
    assert control.lookup("level", 1) == live.lookup("level", 1)
    assert control.ordered("level", "==", 1) == live.ordered("level", "==", 1)


def test_replace_many_delta_handles_added_and_removed_fields():
    index = PayloadIndex(
        ["a", "b"], [{"n": 1}, {"n": 2, "tag": "t"}]
    )
    index.replace_many_delta(
        [
            ("a", {"n": 1}, {"n": 1, "tag": "x"}, ("tag",)),
            ("b", {"n": 2, "tag": "t"}, {"n": 2}, ("tag",)),
        ]
    )
    assert index.lookup("tag", "x") == {"a"}
    assert index.lookup("tag", "t") == set()
    assert index.lookup("n", 1) == {"a"}


def test_replace_many_delta_skips_a_listed_but_unchanged_field():
    original = [("k1", {"n": 1, "s": "a"})]
    control = _index(original)
    live = _index(original)
    changes = [("k1", {"n": 1, "s": "a"}, {"n": 1, "s": "a"}, ("n", "s"))]
    control.replace("k1", {"n": 1, "s": "a"}, {"n": 1, "s": "a"})
    live.replace_many_delta(changes)
    assert control.stats() == live.stats()
    assert live.lookup("s", "a") == {"k1"}


def test_a_delta_that_misses_a_changed_field_leaves_a_stale_posting():
    """The delta is a promise: an unlisted change is caught by a rebuild."""
    index = PayloadIndex(["a"], [{"n": 1, "s": "x"}])
    index.replace_many_delta(
        [("a", {"n": 1, "s": "x"}, {"n": 1, "s": "y"}, ("n",))]
    )
    assert index.lookup("s", "x") == {"a"}
    fresh = PayloadIndex(["a"], [{"n": 1, "s": "y"}])
    assert fresh.lookup("s", "x") == set()
