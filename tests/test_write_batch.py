"""T65: atomic mixed put/delete batches."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import BatchResult, MyceliumDB
from mycelium.store.wal import read_records

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz", **kwargs):
    return MyceliumDB.open(tmp_path / name, dim=4, auto_flush=False, **kwargs)


def _seed(db):
    db.put_many(
        ["a", "b"],
        [[1, 0, 0, 0], [0, 1, 0, 0]],
        [{"v": 1}, {"v": 2}],
    )


def test_write_batch_applies_operations_in_order(tmp_path):
    with _open(tmp_path) as db:
        _seed(db)
        result = db.write_batch(
            [
                {"op": "put", "key": "c", "vector": [0, 0, 1, 0], "payload": {"v": 3}},
                {"op": "delete", "key": "b"},
                {"op": "delete", "key": "missing"},
                {"op": "put", "key": "a", "vector": [0, 0, 0, 1], "payload": {"v": 9}},
            ]
        )
        assert result == BatchResult(written=2, deleted=1, count=2)
        assert list(db.keys()) == ["a", "c"]
        assert db.get("a")[1] == {"v": 9}
        assert db.get("c")[1] == {"v": 3}


def test_write_batch_replays_one_wal_frame(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        db.write_batch(
            [
                {"op": "put", "key": "c", "vector": [0, 0, 1, 0]},
                {"op": "delete", "key": "b"},
                {"op": "put", "key": "a", "vector": [0, 0, 0, 1], "payload": {"v": 9}},
            ]
        )
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "batch"
        assert [item["op"] for item in records[-1]["items"]] == ["put", "delete", "put"]
    with MyceliumDB.open(path, dim=4) as db:
        assert list(db.keys()) == ["a", "c"]
        assert db.get("a")[1] == {"v": 9}
        assert db.get("c")[1] is None


def test_write_batch_uses_compact_codes_after_fit(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=8, compact=True, auto_flush=False) as db:
        db.put_many(
            ["a", "b"],
            [[1] + [0.0] * 7, [0, 1] + [0.0] * 6],
            [{"v": 1}, {"v": 2}],
        )
        db.flush()
        db.write_batch(
            [
                {"op": "put", "key": "c", "vector": [0, 0, 1] + [0.0] * 5},
                {"op": "delete", "key": "b"},
            ]
        )
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "batch"
        assert [item["op"] for item in records[-1]["items"]] == ["put_code", "delete"]
    with MyceliumDB.open(path, dim=8, compact=True) as db:
        assert list(db.keys()) == ["a", "c"]
        assert db.get("c")[0][2] == pytest.approx(1.0, abs=1e-4)


def test_truncated_batch_frame_does_not_apply(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        db.flush()
        db.write_batch(
            [
                {"op": "put", "key": "c", "vector": [0, 0, 1, 0]},
                {"op": "delete", "key": "a"},
            ]
        )
        copy = tmp_path / "copy.npz"
        shutil.copyfile(path, copy)
        shutil.copyfile(Path(f"{path}.wal"), Path(f"{copy}.wal"))
    wal = Path(f"{copy}.wal")
    raw = wal.read_bytes()
    wal.write_bytes(raw[:-4])
    with MyceliumDB.open(copy, dim=4) as db:
        assert list(db.keys()) == ["a", "b"]


def test_write_batch_validation_leaves_no_partial_state(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        before = [
            (record["op"], record.get("key")) for record in read_records(Path(f"{path}.wal"))
        ]

        with pytest.raises(ValueError):
            db.write_batch(
                [
                    {"op": "put", "key": "ok", "vector": [0, 0, 1, 0]},
                    {"op": "nope", "key": "bad"},
                ]
            )
        with pytest.raises(TypeError):
            db.write_batch(
                [
                    {"op": "put", "key": "ok", "vector": [0, 0, 1, 0]},
                    {"op": "put", "key": 3, "vector": [0, 0, 1, 0]},
                ]
            )
        with pytest.raises(ValueError):
            db.write_batch(
                [
                    {"op": "put", "key": "ok", "vector": [0, 0, 1, 0]},
                    {"op": "put", "key": "bad", "vector": [0, 0, 1]},
                ]
            )
        with pytest.raises(TypeError):
            db.write_batch(
                [
                    {"op": "put", "key": "ok", "vector": [0, 0, 1, 0]},
                    {"op": "put", "key": "bad", "vector": [0, 0, 1, 0], "payload": object()},
                ]
            )
        with pytest.raises(TypeError):
            db.write_batch("not operations")
        with pytest.raises(TypeError):
            db.write_batch({"op": "put", "key": "a", "vector": [0, 0, 1, 0]})

        assert "ok" not in db
        assert "bad" not in db
        assert [
            (record["op"], record.get("key")) for record in read_records(Path(f"{path}.wal"))
        ] == before


def test_write_batch_empty_and_read_only(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
        before = [
            (record["op"], record.get("key")) for record in read_records(Path(f"{path}.wal"))
        ]
        assert db.write_batch([]) == BatchResult(written=0, deleted=0, count=2)
        assert [
            (record["op"], record.get("key")) for record in read_records(Path(f"{path}.wal"))
        ] == before
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.write_batch([{"op": "delete", "key": "a"}])


def test_write_batch_cli_json_human_and_validation(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        _seed(db)
    ops = tmp_path / "ops.json"
    ops.write_text(
        json.dumps(
            [
                {"op": "put", "key": "c", "vector": [0, 0, 1, 0], "payload": {"v": 3}},
                {"op": "delete", "key": "b"},
            ]
        ),
        encoding="utf-8",
    )

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    data = run("batch", str(path), "--file", str(ops), "--json")
    assert data.returncode == 0, data.stderr
    result = json.loads(data.stdout)
    assert result["written"] == 1 and result["deleted"] == 1 and result["count"] == 2

    human = run("batch", str(path), "--ops", '[{"op":"delete","key":"c"}]')
    assert human.returncode == 0, human.stderr
    assert "deleted 1" in human.stdout

    bad = run("batch", str(path), "--ops", '{"nope":[]}', "--json")
    assert bad.returncode == 2
    assert json.loads(bad.stdout)["error"]["code"] == "validation"
