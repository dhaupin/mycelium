import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB, ScanItem, ScanPage

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz"):
    return MyceliumDB.open(tmp_path / name, dim=2, auto_flush=False)


def _fill(db):
    db.put_many(
        ["b", "a", "c", "aa", "ab"],
        [[0, 0], [1, 0], [2, 0], [3, 0], [4, 0]],
        [{"g": 1}, {"g": 2}, {"g": 1}, {"g": 2}, {"g": 1}],
    )


def test_scan_is_key_ordered_and_paginated(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        page = db.scan(limit=2)
        assert isinstance(page, ScanPage)
        assert [item.key for item in page.items] == ["a", "aa"]
        assert all(isinstance(item, ScanItem) for item in page.items)
        assert all(item.vector is None for item in page.items)
        assert page.next_after == "aa"
        assert page.has_more is True

        page = db.scan(limit=2, after=page.next_after)
        assert [item.key for item in page.items] == ["ab", "b"]
        page = db.scan(limit=2, after=page.next_after)
        assert [item.key for item in page.items] == ["c"]
        assert page.next_after is None
        assert page.has_more is False


def test_scan_reverse_and_after(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        page = db.scan(reverse=True, limit=2)
        assert [item.key for item in page.items] == ["c", "b"]
        page = db.scan(reverse=True, limit=2, after="b")
        assert [item.key for item in page.items] == ["ab", "aa"]
        assert page.next_after == "aa"


def test_scan_prefix_and_filter(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        assert [item.key for item in db.scan(prefix="a").items] == ["a", "aa", "ab"]
        assert [item.key for item in db.scan(prefix="aa").items] == ["aa"]
        page = db.scan(where={"g": 1}, limit=2)
        assert [item.key for item in page.items] == ["ab", "b"]
        assert page.has_more is True
        page = db.scan(where={"g": 1}, limit=2, after=page.next_after)
        assert [item.key for item in page.items] == ["c"]
        assert page.has_more is False


def test_scan_view_large_compound_filter_never_builds_candidate_set(
    tmp_path, monkeypatch
):
    with _open(tmp_path) as db:
        _fill(db)

        def fail(where):
            raise AssertionError("payload_candidates materialized a key set")

        monkeypatch.setattr(db.store, "payload_candidates", fail)
        view = db.scan_view(
            where={"$and": [{"g": {"$ne": None}}, {"g": {"$ne": 1}}]}
        )
        assert view.keys == ["a", "aa"]
        assert [item.key for item in view.page(limit=1).items] == ["a"]


def test_scan_explicit_half_open_key_range(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        page = db.scan(start="aa", end="c")
        assert [item.key for item in page.items] == ["aa", "ab", "b"]
        assert db.count(start="aa", end="c") == 3
        reverse = db.scan(start="aa", end="c", reverse=True)
        assert [item.key for item in reverse.items] == ["b", "ab", "aa"]
        view = db.scan_view()
        assert [item.key for item in view.page(start="aa", end="c").items] == [
            "aa",
            "ab",
            "b",
        ]


def test_scan_vectors_are_optional(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        item = db.scan(prefix="a", limit=1).items[0]
        assert item.vector is None
        item = db.scan(prefix="a", limit=1, include_vectors=True).items[0]
        assert item.vector.tolist() == [1.0, 0.0]


def test_scan_empty_database_and_empty_match(tmp_path):
    with _open(tmp_path) as db:
        page = db.scan()
        assert page.items == []
        assert page.next_after is None
        assert page.has_more is False
        _fill(db)
        page = db.scan(where={"g": 99})
        assert page.items == []
        assert page.next_after is None
        assert page.has_more is False


def test_scan_mutation_between_pages(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        page = db.scan(limit=2)
        db.put("0", [9, 9], {"g": 1})
        db.put("ac", [9, 9], {"g": 1})
        page = db.scan(limit=3, after=page.next_after)
        assert [item.key for item in page.items] == ["ab", "ac", "b"]
        assert "0" not in [item.key for item in page.items]


def test_scan_rejects_invalid_arguments(tmp_path):
    with _open(tmp_path) as db:
        with pytest.raises(ValueError, match="limit"):
            db.scan(limit=0)
        with pytest.raises(ValueError, match="limit"):
            db.scan(limit=True)
        with pytest.raises(ValueError, match="limit"):
            db.scan(limit=1.5)
        view = db.scan_view()
        with pytest.raises(ValueError, match="limit"):
            view.page(limit=True)
        with pytest.raises(ValueError, match="prefix"):
            db.scan(prefix=1)
        with pytest.raises(ValueError, match="after"):
            db.scan(after=1)
        with pytest.raises(ValueError):
            db.scan(where={"g": {"$bogus": 1}})


def test_scan_cli_json_and_human(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=2, auto_flush=False) as db:
        _fill(db)
    command = [
        sys.executable,
        "-m",
        "mycelium",
        "scan",
        str(path),
        "--prefix",
        "a",
        "--limit",
        "2",
        "--vectors",
        "--json",
    ]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["command"] == "scan"
    assert data["has_more"] is True
    assert data["next_after"] == "aa"
    assert [item["key"] for item in data["results"]] == ["a", "aa"]
    assert data["results"][0]["vector"] == [1.0, 0.0]

    ranged = subprocess.run(
        [
            sys.executable,
            "-m",
            "mycelium",
            "scan",
            str(path),
            "--start",
            "aa",
            "--end",
            "c",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert ranged.returncode == 0, ranged.stderr
    ranged_data = json.loads(ranged.stdout)
    assert ranged_data["start"] == "aa"
    assert ranged_data["end"] == "c"
    assert [item["key"] for item in ranged_data["results"]] == ["aa", "ab", "b"]

    human = subprocess.run(
        [sys.executable, "-m", "mycelium", "scan", str(path), "--limit", "1"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert human.returncode == 0, human.stderr
    assert "scan: 1 records" in human.stdout
    assert "a payload=" in human.stdout


def test_scan_cli_rejects_bad_where_and_limit(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=2, auto_flush=False):
        pass
    bad_where = subprocess.run(
        [sys.executable, "-m", "mycelium", "scan", str(path), "--where", "{"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert bad_where.returncode == 2
    bad_limit = subprocess.run(
        [sys.executable, "-m", "mycelium", "scan", str(path), "--limit", "0"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert bad_limit.returncode == 2


def test_scan_view_is_snapshot_isolated(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        view = db.scan_view()
        first = view.page(limit=2)
        assert [item.key for item in first.items] == ["a", "aa"]

        db.put("0", [9, 9], {"g": 9})
        db.delete("aa")
        db.update("a", payload={"g": 9})
        db.put("d", [8, 8], {"g": 1})

        second = view.page(limit=2, after=first.next_after)
        assert [item.key for item in second.items] == ["ab", "b"]
        assert [item.payload for item in first.items] == [{"g": 2}, {"g": 2}]
        first.items[0].payload["g"] = 99
        assert view.page(limit=1).items[0].payload == {"g": 2}
        assert view.keys == ["a", "aa", "ab", "b", "c"]

        live = db.scan(limit=10)
        assert [item.key for item in live.items] == ["0", "a", "ab", "b", "c", "d"]
        assert live.items[1].payload == {"g": 9}


def test_scan_view_applies_where_and_prefix_at_creation(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        view = db.scan_view(prefix="a", where={"g": 1})
        db.put("ad", [7, 7], {"g": 1})
        assert view.keys == ["ab"]
        page = view.page(limit=10)
        assert [item.key for item in page.items] == ["ab"]


def test_scan_view_reverse_pagination_and_vector_copies(tmp_path):
    with _open(tmp_path) as db:
        _fill(db)
        view = db.scan_view(reverse=True, include_vectors=True)
        assert view.keys == ["c", "b", "ab", "aa", "a"]
        first = view.page(limit=2)
        assert [item.key for item in first.items] == ["c", "b"]
        assert first.items[0].vector.tolist() == [2.0, 0.0]
        first.items[0].vector[0] = 99.0
        second = view.page(limit=2, after=first.next_after)
        assert [item.key for item in second.items] == ["ab", "aa"]
        assert second.items[0].vector.tolist() == [4.0, 0.0]
        assert view.page(limit=2, after=second.next_after).items[0].key == "a"


def _fill_many(db, count=40):
    keys = [f"k{index:03d}" for index in range(count)]
    payloads = [
        {"n": index % 10, "s": f"s{index % 5}"} for index in range(count)
    ]
    db.put_many(
        keys,
        [[float(index), 0.0] for index in range(count)],
        payloads,
    )
    return keys, payloads


def test_scan_broad_cross_field_or_walks_without_candidate_set(
    tmp_path, monkeypatch
):
    with _open(tmp_path) as db:
        keys, payloads = _fill_many(db)
        where = {"$or": [{"n": {"$gt": 1}}, {"s": "s3"}]}
        matched = [
            key
            for key, payload in zip(keys, payloads)
            if payload["n"] > 1 or payload["s"] == "s3"
        ]
        assert len(matched) * 4 > len(keys)

        def fail(where):
            raise AssertionError("materialized a candidate key set")

        monkeypatch.setattr(db.store, "payload_candidate_count", fail)
        monkeypatch.setattr(db.store, "payload_candidates", fail)
        page = db.scan(where=where, limit=3)
        assert [item.key for item in page.items] == matched[:3]
        assert page.next_after == matched[2]
        assert page.has_more is True
        first = page.items[0]
        expected_n = payloads[keys.index(first.key)]["n"]
        first.payload["n"] = 999
        assert db.get(first.key)[1]["n"] == expected_n
        second = db.scan(where=where, limit=3, after=page.next_after)
        assert [item.key for item in second.items] == matched[3:6]
        reverse = db.scan(where=where, limit=3, reverse=True)
        assert [item.key for item in reverse.items] == matched[::-1][:3]
        assert reverse.has_more is True
        view = db.scan_view(where=where)
        assert view.keys == matched
        reverse_view = db.scan_view(where=where, reverse=True)
        assert reverse_view.keys == matched[::-1]


def test_scan_broad_and_filter_walks_without_candidate_set(
    tmp_path, monkeypatch
):
    with _open(tmp_path) as db:
        keys, payloads = _fill_many(db)
        where = {"$and": [{"n": {"$lt": 8}}, {"s": {"$ne": "s4"}}]}
        matched = [
            key
            for key, payload in zip(keys, payloads)
            if payload["n"] < 8 and payload["s"] != "s4"
        ]
        assert len(matched) * 4 > len(keys)

        def fail(where):
            raise AssertionError("materialized a candidate key set")

        monkeypatch.setattr(db.store, "payload_candidate_count", fail)
        monkeypatch.setattr(db.store, "payload_candidates", fail)
        page = db.scan(where=where, limit=5, reverse=True)
        assert [item.key for item in page.items] == matched[::-1][:5]
        view = db.scan_view(where=where)
        assert view.keys == matched


def test_scan_selective_filter_uses_candidates_and_zero_estimate_is_empty(
    tmp_path, monkeypatch
):
    with _open(tmp_path) as db:
        keys, payloads = _fill_many(db)
        selected_where = {"$and": [{"n": 3}, {"s": "s3"}]}
        selected = [
            key
            for key, payload in zip(keys, payloads)
            if payload["n"] == 3 and payload["s"] == "s3"
        ]
        original = db.store.payload_candidates
        calls = []

        def spy(where):
            calls.append(where)
            return original(where)

        def fail(where):
            raise AssertionError("materialized a candidate key set")

        monkeypatch.setattr(db.store, "payload_candidates", spy)
        monkeypatch.setattr(db.store, "payload_candidate_count", fail)
        page = db.scan(where=selected_where, limit=2)
        assert calls == [selected_where]
        assert [item.key for item in page.items] == selected[:2]
        assert page.has_more is True
        assert db.scan_view(where=selected_where).keys == selected

        monkeypatch.setattr(db.store, "payload_candidates", fail)
        zero_where = {"$or": [{"n": 999}, {"s": "missing"}]}
        empty_page = db.scan(where=zero_where)
        assert empty_page.items == []
        assert empty_page.next_after is None
        assert empty_page.has_more is False
        assert db.scan_view(where=zero_where).keys == []
