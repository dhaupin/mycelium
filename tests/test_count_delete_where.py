"""T66: filtered counts and payload-filtered deletion."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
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
