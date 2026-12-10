"""T70: key-range scans and deletes."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium.store.wal import read_records

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["a", "b", "c", "d", "e"]


def _seed(db):
    db.put_many(
        KEYS,
        [[1 if index == offset else 0.0 for index in range(8)] for offset in range(5)],
        [{"n": offset} for offset in range(5)],
    )


def test_delete_range_is_half_open_and_one_frame(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        assert db.delete_range("b", "d") == 2
        assert sorted(db.keys()) == ["a", "d", "e"]
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "delete_many"
        assert records[-1]["keys"] == ["b", "c"]
    with MyceliumDB.open(path, dim=8) as db:
        assert sorted(db.keys()) == ["a", "d", "e"]


def test_delete_range_optional_bounds_and_noop(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        assert db.delete_range(None, "b") == 1
        assert sorted(db.keys()) == ["b", "c", "d", "e"]
        assert db.delete_range("d", None) == 2
        assert sorted(db.keys()) == ["b", "c"]
        frame_count = len(list(read_records(Path(f"{path}.wal"))))
        assert db.delete_range("x", "z") == 0
        assert db.delete_range("b", "b") == 0
        assert len(list(read_records(Path(f"{path}.wal")))) == frame_count


def test_delete_range_validates_bounds(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        with pytest.raises(ValueError):
            db.delete_range()
        with pytest.raises(ValueError):
            db.delete_range(1, "b")
        with pytest.raises(ValueError):
            db.delete_range("a", 2)
    with MyceliumDB.open(path, dim=8, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.delete_range("a", "b")


def test_scan_before_bounds(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        _seed(db)
        assert [item.key for item in db.scan(before="d").items] == ["a", "b", "c"]
        assert [item.key for item in db.scan(after="b", before="e").items] == ["c", "d"]
        assert [item.key for item in db.scan(before="d", reverse=True).items] == [
            "c",
            "b",
            "a",
        ]
        assert [item.key for item in db.scan(before="a").items] == []
        with pytest.raises(ValueError):
            db.scan(before=1)


def test_range_cli(tmp_path):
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

    scanned = run("scan", str(path), "--before", "d", "--json")
    assert scanned.returncode == 0, scanned.stderr
    assert [item["key"] for item in json.loads(scanned.stdout)["results"]] == [
        "a",
        "b",
        "c",
    ]

    deleted = run(
        "delete-range", str(path), "--start", "b", "--end", "d", "--json"
    )
    assert deleted.returncode == 0, deleted.stderr
    body = json.loads(deleted.stdout)
    assert body["deleted"] == 2 and body["count"] == 3

    human = run("delete-range", str(path), "--start", "d")
    assert human.returncode == 0, human.stderr
    assert human.stdout.strip() == "deleted 2 records (1 remain)"
    assert run("delete-range", str(path)).returncode == 2
