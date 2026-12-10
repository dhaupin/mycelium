"""T67: bulk payload updates over a filter."""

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
        ["a", "b", "c", "d"],
        [
            [1] + [0.0] * 7,
            [0, 1] + [0.0] * 6,
            [0, 0, 1] + [0.0] * 5,
            [0, 0, 0, 1] + [0.0] * 4,
        ],
        [
            {"kind": "keep", "score": 1},
            {"kind": "drop", "score": 2},
            {"kind": "drop", "score": 3},
            {"kind": "keep", "score": 4},
        ],
    )


def test_update_where_merges_and_preserves_vectors(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        before = {key: db.get(key)[0].tolist() for key in db.keys()}
        assert db.update_where({"kind": "drop"}, merge_payload={"seen": True}) == 2
        after = {key: db.get(key)[0].tolist() for key in db.keys()}
        assert after == before
        assert db.get("b")[1] == {"kind": "drop", "score": 2, "seen": True}
        assert db.get("c")[1] == {"kind": "drop", "score": 3, "seen": True}
        assert db.get("a")[1] == {"kind": "keep", "score": 1}
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "batch"
        assert [item["key"] for item in records[-1]["items"]] == ["b", "c"]
    with MyceliumDB.open(path, dim=8) as db:
        assert db.get("b")[1] == {"kind": "drop", "score": 2, "seen": True}


def test_update_where_replaces_payloads_and_noops(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        assert db.update_where({"score": {"$gte": 4}}, payload={"kind": "top"}) == 1
        assert db.get("d")[1] == {"kind": "top"}
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["items"][0]["key"] == "d"
        frame_count = len(records)
        assert db.update_where({"kind": "missing"}, payload={"kind": "top"}) == 0
        assert len(list(read_records(Path(f"{path}.wal")))) == frame_count


def test_update_where_validates_arguments(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)
        with pytest.raises(ValueError):
            db.update_where(None, payload={})
        with pytest.raises(ValueError):
            db.update_where({"kind": "drop"})
        with pytest.raises(ValueError):
            db.update_where({"kind": "drop"}, payload={}, merge_payload={})
        with pytest.raises(TypeError):
            db.update_where({"kind": "drop"}, merge_payload=[])
        with pytest.raises(ValueError):
            db.update_where({"score": {"$bogus": 1}}, payload={})
    with MyceliumDB.open(path, dim=8, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.update_where({"kind": "drop"}, payload={})


def test_update_where_cli(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        _seed(db)

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    updated = run(
        "update-where",
        str(path),
        "--where",
        '{"kind":"drop"}',
        "--merge-payload",
        '{"seen":true}',
        "--json",
    )
    assert updated.returncode == 0, updated.stderr
    body = json.loads(updated.stdout)
    assert body["updated"] == 2 and body["count"] == 4

    human = run(
        "update-where",
        str(path),
        "--where",
        '{"score":{"$gte":4}}',
        "--payload",
        '{"kind":"top"}',
    )
    assert human.returncode == 0, human.stderr
    assert human.stdout.strip() == "updated 1 records (4 remain)"

    assert run("update-where", str(path), "--where", '{"kind":"drop"}').returncode == 2
    assert (
        run(
            "update-where",
            str(path),
            "--where",
            '{"kind":"drop"}',
            "--payload",
            "{}",
            "--merge-payload",
            "{}",
        ).returncode
        == 2
    )
    assert (
        run(
            "update-where",
            str(path),
            "--where",
            '{"kind":"drop"}',
            "--merge-payload",
            "[]",
        ).returncode
        == 2
    )
