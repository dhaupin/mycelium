"""T72: bounded counts over keys and payloads."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["a", "b", "c", "d", "e"]


def _seed(db):
    db.put_many(
        KEYS,
        [[1 if index == offset else 0.0 for index in range(8)] for offset in range(5)],
        [{"n": offset} for offset in range(5)],
    )


def test_count_key_bounds_are_exclusive(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        _seed(db)
        assert db.count() == 5
        assert db.count(prefix="") == 5
        assert db.count(prefix="c") == 1
        assert db.count(after="b", before="e") == 2
        assert db.count(after="b") == 3
        assert db.count(before="c") == 2
        assert db.count(after="b", before="b") == 0
        assert db.count(prefix="d", after="a") == 1


def test_count_bounds_compose_with_filters(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        _seed(db)
        assert db.count({"n": {"$gte": 3}}) == 2
        assert db.count({"n": {"$gte": 3}}, before="d") == 0
        assert db.count({"n": {"$gte": 2}}, after="b", before="e") == 2
        assert db.count({"n": 2}, prefix="d") == 0
        assert db.count({"n": {"$gte": 0}}, prefix="c") == 1


def test_count_validates_bounds(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        _seed(db)
        with pytest.raises(ValueError):
            db.count(prefix=1)
        with pytest.raises(ValueError):
            db.count(after=1)
        with pytest.raises(ValueError):
            db.count(before=1)


def test_count_bounds_cli(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        _seed(db)

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    result = run(
        "count", str(path), "--after", "b", "--before", "e", "--json"
    )
    assert result.returncode == 0, result.stderr
    body = json.loads(result.stdout)
    assert body["count"] == 2
    assert body["prefix"] is None
    assert body["after"] == "b" and body["before"] == "e"

    combined = run(
        "count",
        str(path),
        "--prefix",
        "c",
        "--where",
        '{"n":{"$gte":0}}',
        "--json",
    )
    assert combined.returncode == 0, combined.stderr
    assert json.loads(combined.stdout)["count"] == 1
    assert run("count", str(path)).stdout.strip() == "count: 5"
