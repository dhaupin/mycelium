"""T63: prefix deletion and full clear."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium.store.wal import read_records

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz", **kwargs):
    return MyceliumDB.open(tmp_path / name, dim=4, auto_flush=False, **kwargs)


def _seed(db):
    db.put_many(
        ["doc-1", "doc-2", "docx", "other"],
        [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
        [{"v": 1}, {"v": 2}, {"v": 3}, {"v": 4}],
    )


def test_delete_prefix_respects_boundaries_and_key_order(tmp_path):
    with _open(tmp_path) as db:
        _seed(db)
        assert db.delete_prefix("doc-", limit=1) == 1
        assert list(db.keys()) == ["doc-2", "docx", "other"]
        assert db.delete_prefix("doc-") == 1
        assert list(db.keys()) == ["docx", "other"]
        assert db.delete_prefix("missing") == 0
        assert db.delete_prefix("") == 2
        assert list(db.keys()) == []
        assert db.clear() == 0


def test_delete_prefix_replays_from_one_wal_frame(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        assert db.delete_prefix("doc-", limit=2) == 2
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "delete_many"
        assert records[-1]["keys"] == ["doc-1", "doc-2"]
    with MyceliumDB.open(path, dim=4) as db:
        assert list(db.keys()) == ["docx", "other"]


def test_delete_prefix_validates_arguments_and_read_only(tmp_path):
    with _open(tmp_path) as db:
        _seed(db)
        with pytest.raises(TypeError):
            db.delete_prefix(1)
        with pytest.raises(TypeError):
            db.delete_prefix("doc-", limit=True)
        with pytest.raises(TypeError):
            db.delete_prefix("doc-", limit=1.0)
        with pytest.raises(ValueError):
            db.delete_prefix("doc-", limit=0)
        with pytest.raises(ValueError):
            db.delete_prefix("doc-", limit=-1)
    with MyceliumDB.open(tmp_path / "db.npz", dim=4, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.delete_prefix("doc-")
        with pytest.raises(PermissionError):
            db.clear()


def test_delete_prefix_cli_json_human_and_validation(tmp_path):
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

    limited = run(
        "delete-prefix", str(path), "--prefix", "doc-", "--limit", "1", "--json"
    )
    assert limited.returncode == 0, limited.stderr
    data = json.loads(limited.stdout)
    assert data["deleted"] == 1
    assert data["count"] == 3

    human = run("delete-prefix", str(path), "--prefix", "doc-")
    assert human.returncode == 0, human.stderr
    assert "deleted 1 keys with prefix 'doc-'" in human.stdout

    cleared = run("clear", str(path), "--json")
    assert cleared.returncode == 0, cleared.stderr
    assert json.loads(cleared.stdout)["deleted"] == 2

    invalid = run(
        "delete-prefix", str(path), "--prefix", "doc-", "--limit", "0", "--json"
    )
    assert invalid.returncode == 2
    assert json.loads(invalid.stdout)["error"]["code"] == "validation"
