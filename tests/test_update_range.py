"""T71: key-range payload updates."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium.store.wal import read_records

ROOT = Path(__file__).resolve().parents[1]
KEYS = ["a", "b", "c", "d"]


def _seed(db):
    db.put_many(
        KEYS,
        [[1 if index == offset else 0.0 for index in range(8)] for offset in range(4)],
        [{"n": offset} for offset in range(4)],
    )


def test_update_range_replaces_payloads_and_keeps_vectors(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        vectors = {key: db.get(key)[0] for key in KEYS}
        assert db.update_range("b", "d", payload={"r": 1}) == 2
        assert db.get("a")[1] == {"n": 0}
        for key in ("b", "c"):
            vector, payload = db.get(key)
            assert payload == {"r": 1}
            assert vector == pytest.approx(vectors[key])
        assert db.get("d")[1] == {"n": 3}
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "batch"
        assert [op["key"] for op in records[-1]["items"]] == ["b", "c"]


def test_update_range_merges_and_validates(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        assert db.update_range(None, "b", merge_payload={"seen": True}) == 1
        assert db.get("a")[1] == {"n": 0, "seen": True}
        assert db.get("b")[1] == {"n": 1}
        frame_count = len(list(read_records(Path(f"{path}.wal"))))

        assert db.update_range("x", "z", payload={"r": 1}) == 0
        assert len(list(read_records(Path(f"{path}.wal")))) == frame_count

        with pytest.raises(ValueError):
            db.update_range()
        with pytest.raises(ValueError):
            db.update_range(1, "b", payload={})
        with pytest.raises(ValueError):
            db.update_range("a", 2, payload={})
        with pytest.raises(ValueError):
            db.update_range("a", "b")
        with pytest.raises(ValueError):
            db.update_range("a", "b", payload={}, merge_payload={})
        with pytest.raises(TypeError):
            db.update_range("a", "b", merge_payload=[])

    with MyceliumDB.open(path, dim=8, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.update_range("a", "b", payload={})


def test_update_range_rejects_merge_into_non_object(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put("a", [1] + [0.0] * 7, None)
        with pytest.raises(TypeError):
            db.update_range("a", "b", merge_payload={"x": 1})
        assert db.get("a")[1] is None


def test_update_range_cli(tmp_path):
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

    updated = run(
        "update-range",
        str(path),
        "--start",
        "b",
        "--end",
        "d",
        "--merge-payload",
        '{"r":1}',
        "--json",
    )
    assert updated.returncode == 0, updated.stderr
    body = json.loads(updated.stdout)
    assert body["updated"] == 2 and body["count"] == 4

    human = run("update-range", str(path), "--start", "d", "--payload", '{"r":2}')
    assert human.returncode == 0, human.stderr
    assert human.stdout.strip() == "updated 1 records (4 remain)"
    assert run("update-range", str(path), "--payload", "{}").returncode == 2
    assert (
        run("update-range", str(path), "--start", "a", "--end", "b").returncode == 2
    )
