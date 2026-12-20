"""T66: filtered counts and payload-filtered deletion."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium.filters import matches
from mycelium.store.wal import read_records

ROOT = Path(__file__).resolve().parents[1]


def _seed(db):
    db.put_many(
        ["a", "b", "c", "d", "e"],
        [
            [1, 0, 0, 0],
            [0, 1, 0, 0],
            [0, 0, 1, 0],
            [0, 0, 0, 1],
            [1, 1, 0, 0],
        ],
        [
            {"kind": "keep", "score": 1},
            {"kind": "drop", "score": 2},
            {"kind": "drop", "score": 3},
            {"kind": "keep", "score": 4},
            None,
        ],
    )


def test_count_uses_filters_and_existence(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        _seed(db)
        assert db.count() == 5
        assert db.count({"kind": "drop"}) == 2
        assert db.count({"score": {"$gte": 3}}) == 2
        assert db.count({"kind": {"$in": ["keep", "drop"]}}) == 4
        assert db.count({"kind": {"$exists": False}}) == 1
        assert db.count({"kind": "missing"}) == 0
        with pytest.raises(ValueError):
            db.count({"score": {"$bogus": 1}})
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, readonly=True) as db:
        assert db.count({"kind": "drop"}) == 2


def test_count_exact_index_path_avoids_materializing_keys(tmp_path, monkeypatch):
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        _seed(db)
        db.build_payload_index()
        store = db.store

        def fail_plan(where):
            raise AssertionError("payload_plan materialized keys")

        monkeypatch.setattr(store, "payload_plan", fail_plan)
        assert db.count({"score": {"$gte": 2}}) == 3
        assert db.count({"score": {"$gte": 1, "$lt": 4}}) == 3
        assert db.count({"kind": {"$in": ["drop", "drop", "keep"]}}) == 4
        assert db.count({"kind": {"$nin": ["drop", "keep"]}}) == 0
        assert db.count({"kind": {"$ne": "drop"}}) == 2
        assert db.count({"kind": {"$exists": False}}) == 1
        assert db.count({"missing": {"$exists": False}}) == 5
        assert db.count({"score": {"$in": [2, 2.0, 3]}}) == 2
        assert db.count({"kind": "missing"}) == 0


def test_bounded_count_exact_index_path_avoids_materializing_keys(
    tmp_path, monkeypatch
):
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        _seed(db)
        db.build_payload_index()
        store = db.store

        def fail_plan(where):
            raise AssertionError("payload_plan materialized keys")

        monkeypatch.setattr(store, "payload_plan", fail_plan)
        range_calls = []
        original_range = store.payload_exact_count_in_range

        def spy_range(where, low, high):
            result = original_range(where, low, high)
            range_calls.append((where, low, high, result))
            return result

        monkeypatch.setattr(store, "payload_exact_count_in_range", spy_range)
        cases = [
            ({"score": {"$gte": 2}}, {"start": "b", "end": "d"}, 2),
            ({"kind": "drop"}, {"start": "b", "end": "e"}, 2),
            ({"kind": {"$in": ["drop", "keep"]}}, {"after": "a", "before": "d"}, 2),
            ({"kind": {"$ne": "drop"}}, {"start": "a"}, 2),
            ({"kind": {"$exists": False}}, {"start": "a"}, 1),
            ({"score": {"$gt": 1, "$lt": 4}}, {"start": "a", "end": "e"}, 2),
            ({"kind": "drop"}, {"after": "e"}, 0),
            ({"kind": "drop"}, {"prefix": "a"}, 0),
            ({"kind": "drop"}, {"start": "b"}, 2),
            ({"kind": "drop"}, {"start": ""}, 2),
            ({"kind": "missing"}, {"start": "a"}, 0),
        ]
        for where, bounds, expected in cases:
            assert db.count(where, **bounds) == expected, (where, bounds)
            expected_rows = sum(
                1
                for key in db.store.ordered_keys()
                if matches(db.store._payload_ref(key), where)
                and (
                    bounds.get("prefix") is None
                    or key.startswith(bounds["prefix"])
                )
                and (bounds.get("start") is None or key >= bounds["start"])
                and (bounds.get("end") is None or key < bounds["end"])
                and (bounds.get("after") is None or key > bounds["after"])
                and (bounds.get("before") is None or key < bounds["before"])
            )
            assert expected_rows == expected, (where, bounds)
        assert range_calls
        assert any(
            where == {"kind": "drop"} and low == "b" and high == "e"
            for where, low, high, _result in range_calls
        )


def test_bounded_count_respects_prefix_without_exact_set(tmp_path, monkeypatch):
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        db.put_many(
            ["p1", "p2", "q1"],
            [[1.0, 0.0, 0.0, 0.0]] * 3,
            [{"n": 1}, {"n": 2}, {"n": 2}],
        )
        db.build_payload_index()
        store = db.store
        monkeypatch.setattr(
            store,
            "payload_plan",
            lambda where: (_ for _ in ()).throw(
                AssertionError("payload_plan materialized keys")
            ),
        )
        assert db.count({"n": 2}, prefix="p") == 1
        assert db.count({"n": 2}, prefix="q") == 1
        assert db.count({"n": 2}, prefix="p", start="p1", end="p3") == 1
        assert db.count({"n": 1}, prefix="p", start="p2") == 0


def test_key_separator_cache_tracks_puts_and_deletes(tmp_path):
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, auto_flush=False) as db:
        db.put_many(["a", "b"], [[1.0, 0.0, 0.0, 0.0]] * 2)
        assert db.store.has_key_separator("\x1f") is False
        db.put_many(["a\x1fhidden"], [[1.0, 0.0, 0.0, 0.0]])
        assert db.store.has_key_separator("\x1f") is True
        db.delete("a\x1fhidden")
        assert db.store.has_key_separator("\x1f") is False


def test_delete_where_removes_in_key_order_and_replays(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        assert db.delete_where({"kind": "drop"}) == 2
        assert list(db.keys()) == ["a", "d", "e"]
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "delete_many"
        assert records[-1]["keys"] == ["b", "c"]
        assert db.delete_where({"kind": "missing"}) == 0
    with MyceliumDB.open(path, dim=4) as db:
        assert list(db.keys()) == ["a", "d", "e"]
        assert db.count({"kind": "keep"}) == 2


def test_delete_where_validates_filters_and_read_only(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        with pytest.raises(ValueError):
            db.delete_where(None)
        with pytest.raises(ValueError):
            db.delete_where([])
        with pytest.raises(ValueError):
            db.delete_where({"score": {"$bogus": 1}})
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.delete_where({"kind": "drop"})


def test_count_and_delete_where_cli(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    counted = run("count", str(path), "--where", '{"kind":"drop"}', "--json")
    assert counted.returncode == 0, counted.stderr
    assert json.loads(counted.stdout)["count"] == 2

    human = run("count", str(path))
    assert human.returncode == 0, human.stderr
    assert human.stdout.strip() == "count: 5"

    deleted = run("delete-where", str(path), "--where", '{"kind":"drop"}', "--json")
    assert deleted.returncode == 0, deleted.stderr
    result = json.loads(deleted.stdout)
    assert result["deleted"] == 2 and result["count"] == 3

    bad = run("count", str(path), "--where", '{"score":{"$bogus":1}}', "--json")
    assert bad.returncode == 2
    assert json.loads(bad.stdout)["error"]["code"] == "validation"
    assert run("delete-where", str(path)).returncode == 2
