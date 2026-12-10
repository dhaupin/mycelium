"""T64: batch reads in input order with misses preserved."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import GetItem, MyceliumDB

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz", **kwargs):
    return MyceliumDB.open(tmp_path / name, dim=4, auto_flush=False, **kwargs)


def test_get_many_preserves_order_duplicates_and_misses(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        db.put("b", [0, 1, 0, 0], None)
        items = db.get_many(["b", "missing", "a", "b"])
        assert [item.key for item in items] == ["b", "missing", "a", "b"]
        assert [item.found for item in items] == [True, False, True, True]
        assert items[0].vector.tolist() == [0, 1, 0, 0]
        assert items[0].payload is None
        assert items[1] == GetItem("missing", None, None, False)
        assert items[2].payload == {"v": 1}
        assert items[3].vector.tolist() == [0, 1, 0, 0]
        assert db.get_many([]) == []


def test_get_many_rejects_bad_key_inputs(tmp_path):
    with _open(tmp_path) as db:
        with pytest.raises(TypeError):
            db.get_many("ab")
        with pytest.raises(TypeError):
            db.get_many(b"ab")
        with pytest.raises(TypeError):
            db.get_many(["a", 1])
        with pytest.raises(TypeError):
            db.get_many([None])


def test_get_many_reads_read_only_and_copies_vectors(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put("a", [1, 0, 0, 0], {"v": 1})
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        item = db.get_many(["a"])[0]
        item.vector[0] = 9
        assert db.get("a")[0].tolist() == [1, 0, 0, 0]


def test_get_many_cli_json_human_and_validation(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b"],
            [[1, 0, 0, 0], [0, 1, 0, 0]],
            [{"v": 1}, {"v": 2}],
        )

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    result = run(
        "get-many", str(path), "--keys", '["b","missing","a"]', "--json"
    )
    assert result.returncode == 0, result.stderr
    data = json.loads(result.stdout)
    assert data["requested"] == 3
    assert data["found"] == 2
    assert [item["key"] for item in data["results"]] == ["b", "missing", "a"]
    assert data["results"][1] == {
        "key": "missing",
        "found": False,
        "vector": None,
        "payload": None,
    }
    assert data["results"][0]["vector"] == [0.0, 1.0, 0.0, 0.0]

    human = run("get-many", str(path), "--keys", '["a","missing"]')
    assert human.returncode == 0, human.stderr
    assert "2 requested, 1 found" in human.stdout
    assert "a: vector=" in human.stdout
    assert "missing: missing" in human.stdout

    invalid = run("get-many", str(path), "--keys", '["a",1]', "--json")
    assert invalid.returncode == 2
    assert json.loads(invalid.stdout)["error"]["code"] == "validation"
