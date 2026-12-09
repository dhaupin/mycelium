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
