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
