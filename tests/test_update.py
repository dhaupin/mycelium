"""T62: partial record updates and payload merges."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz", **kwargs):
    return MyceliumDB.open(tmp_path / name, dim=4, auto_flush=False, **kwargs)


def test_update_replaces_vector_and_payload_independently(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"x": 1, "y": 2})
        assert db.update("a", vector=[0, 1, 0, 0]) is True
        vector, payload = db.get("a")
        assert vector.tolist() == [0, 1, 0, 0]
        assert payload == {"x": 1, "y": 2}

        assert db.update("a", payload={"only": True}) is True
        vector, payload = db.get("a")
        assert vector.tolist() == [0, 1, 0, 0]
        assert payload == {"only": True}

        assert db.update("a", payload=None) is True
        assert db.get("a")[1] is None


def test_update_merges_payload_shallowly(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"keep": 1, "nested": {"a": 1}, "replace": 1})
        changes = {"replace": 2, "nested": {"b": 2}, "new": 3}
        assert db.update("a", merge_payload=changes) is True
        assert changes == {"replace": 2, "nested": {"b": 2}, "new": 3}
        assert db.get("a")[1] == {
            "keep": 1,
            "nested": {"b": 2},
            "replace": 2,
            "new": 3,
        }


def test_update_missing_key_and_create_rules(tmp_path):
    with _open(tmp_path) as db:
        assert db.update("missing", payload={"x": 1}) is False
        assert db.update("missing", merge_payload={"x": 1}) is False
        with pytest.raises(ValueError):
            db.update("missing", payload={"x": 1}, create=True)
        with pytest.raises(ValueError):
            db.update("missing", merge_payload={"x": 1}, create=True)
        assert db.update(
            "created", vector=[0, 0, 1, 0], merge_payload={"x": 1}, create=True
        ) is True
        assert db.get("created")[1] == {"x": 1}
        assert db.update(
            "created2", vector=[0, 0, 0, 1], payload={"x": 2}, create=True
        ) is True
        assert db.get("created2")[1] == {"x": 2}


def test_update_rejects_bad_combinations_and_targets(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"x": 1})
        with pytest.raises(ValueError):
            db.update("a")
        with pytest.raises(ValueError):
            db.update("a", payload={"x": 2}, merge_payload={"y": 3})
        with pytest.raises(TypeError):
            db.update("a", merge_payload=[("x", 2)])
        db.put("scalar", [0, 1, 0, 0], "not-an-object")
        with pytest.raises(TypeError):
            db.update("scalar", merge_payload={"x": 2})


def test_update_replays_and_rejects_read_only(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put("a", [1, 0, 0, 0], {"x": 1})
        assert db.update("a", vector=[0, 1, 0, 0], merge_payload={"y": 2}) is True
    with MyceliumDB.open(path, dim=4) as db:
        vector, payload = db.get("a")
        assert vector.tolist() == [0, 1, 0, 0]
        assert payload == {"x": 1, "y": 2}
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.update("a", payload={"x": 9})


def test_update_cli_json_human_and_validation(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put("a", [1, 0, 0, 0], {"x": 1, "y": 2})

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    merged = run(
        "update",
        str(path),
        "--key",
        "a",
        "--merge-payload",
        '{"y":3,"z":4}',
        "--json",
    )
    assert merged.returncode == 0, merged.stderr
    data = json.loads(merged.stdout)
    assert data["updated"] is True
    assert data["count"] == 1

    unchanged = run("update", str(path), "--key", "missing", "--payload", "null", "--json")
    assert unchanged.returncode == 0, unchanged.stderr
    assert json.loads(unchanged.stdout)["updated"] is False

    created = run(
        "update",
        str(path),
        "--key",
        "b",
        "--vector",
        "[0,1,0,0]",
        "--merge-payload",
        '{"n":1}',
        "--create",
        "--json",
    )
    assert created.returncode == 0, created.stderr
    assert json.loads(created.stdout)["updated"] is True

    human = run("update", str(path), "--key", "a", "--payload", '{"only":true}')
    assert human.returncode == 0, human.stderr
    assert "updated a" in human.stdout

    invalid = run(
        "update",
        str(path),
        "--key",
        "a",
        "--payload",
        "{}",
        "--merge-payload",
        "{}",
        "--json",
    )
    assert invalid.returncode == 2
    assert json.loads(invalid.stdout)["error"]["code"] == "validation"

    empty = run("update", str(path), "--key", "a", "--json")
    assert empty.returncode == 2
