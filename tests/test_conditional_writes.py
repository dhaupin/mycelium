"""T60: compare-and-set, conditional delete, and batch delete."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import MyceliumDB
from mycelium.store.wal import decode_record, encode_record, read_records

ROOT = Path(__file__).resolve().parents[1]


def _open(tmp_path, name="db.npz", **kwargs):
    return MyceliumDB.open(tmp_path / name, dim=4, auto_flush=False, **kwargs)


def test_compare_and_set_create_and_mismatch(tmp_path):
    with _open(tmp_path) as db:
        assert db.compare_and_set("a", [1, 0, 0, 0], {"v": 1}, create=True) is True
        assert db.compare_and_set("a", [2, 0, 0, 0], {"v": 2}, create=True) is False
        assert db.compare_and_set("b", [1, 0, 0, 0], {"v": 1}) is False
        assert db.compare_and_set(
            "a", [2, 0, 0, 0], {"v": 2}, expected_payload={"v": 9}
        ) is False
        assert db.compare_and_set(
            "a", [2, 0, 0, 0], {"v": 2}, expected_payload={"v": 1}
        ) is True
        assert db.get("a")[1] == {"v": 2}
        assert db.compare_and_set("a", [3, 0, 0, 0], {"v": 3}) is False


def test_compare_and_set_uses_json_equality_and_exact_vectors(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"v": 1, "flag": True})
        assert db.compare_and_set(
            "a", [9, 0, 0, 0], {"v": 9}, expected_payload={"v": 1.0, "flag": True}
        ) is True
        db.put("a", [1, 0, 0, 0], {"v": 1, "flag": True})
        assert db.compare_and_set(
            "a", [9, 0, 0, 0], {"v": 9}, expected_payload={"v": 1, "flag": 1}
        ) is False
        assert db.compare_and_set(
            "a", [9, 0, 0, 0], {"v": 9}, expected_vector=[1, 0, 0, 0]
        ) is True
        assert db.compare_and_set(
            "a", [8, 0, 0, 0], {"v": 8}, expected_vector=[1, 0, 0, 0]
        ) is False


def test_delete_if_requires_a_match(tmp_path):
    with _open(tmp_path) as db:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        assert db.delete_if("missing", expected_payload={"v": 1}) is False
        assert db.delete_if("a") is False
        assert db.delete_if("a", expected_payload={"v": 2}) is False
        assert db.delete_if("a", expected_payload={"v": 1}) is True
        assert "a" not in db


def test_delete_many_counts_unique_existing_keys(tmp_path):
    with _open(tmp_path) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 0, 0, 0], [2, 0, 0, 0]],
            [{"v": 1}, {"v": 2}, {"v": 3}],
        )
        assert db.delete_many(["a", "b", "x", "a"]) == 2
        assert list(db.keys()) == ["c"]
        assert db.delete_many([]) == 0
        with pytest.raises(TypeError):
            db.delete_many(["c", 1])


def test_delete_many_replays_from_one_wal_frame(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put_many(
            ["a", "b", "c"],
            [[0, 0, 0, 0], [1, 0, 0, 0], [2, 0, 0, 0]],
            [{"v": 1}, {"v": 2}, {"v": 3}],
        )
        assert db.delete_many(["a", "b"]) == 2
        records = list(read_records(Path(f"{path}.wal")))
        assert [record["op"] for record in records][-1] == "delete_many"
        assert records[-1]["keys"] == ["a", "b"]
    with MyceliumDB.open(path, dim=4) as db:
        assert list(db.keys()) == ["c"]


def test_delete_many_wal_round_trip():
    record = {"op": "delete_many", "keys": ["a", "b"]}
    assert decode_record(encode_record(record)[4:]) == record


def test_conditional_writes_reject_read_only_handles(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put("a", [0, 0, 0, 0], {"v": 1})
    with MyceliumDB.open(path, dim=4, readonly=True) as db:
        with pytest.raises(PermissionError):
            db.compare_and_set("a", [1, 0, 0, 0], {"v": 2}, expected_payload={"v": 1})
        with pytest.raises(PermissionError):
            db.delete_if("a", expected_payload={"v": 1})
        with pytest.raises(PermissionError):
            db.delete_many(["a"])


def test_conditional_cli_json_and_human(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False) as db:
        db.put("a", [0, 0, 0, 0], {"v": 1})

    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )

    ok = run(
        "compare-and-set",
        str(path),
        "--key",
        "a",
        "--vector",
        "[1,0,0,0]",
        "--payload",
        '{"v":2}',
        "--expected-payload",
        '{"v":1}',
        "--json",
    )
    assert ok.returncode == 0, ok.stderr
    assert json.loads(ok.stdout)["updated"] is True

    unchanged = run(
        "compare-and-set",
        str(path),
        "--key",
        "a",
        "--vector",
        "[2,0,0,0]",
        "--expected-payload",
        '{"v":1}',
        "--json",
    )
    assert unchanged.returncode == 0, unchanged.stderr
    assert json.loads(unchanged.stdout)["updated"] is False

    deleted = run(
        "delete-if",
        str(path),
        "--key",
        "a",
        "--expected-payload",
        '{"v":2}',
        "--json",
    )
    assert deleted.returncode == 0, deleted.stderr
    assert json.loads(deleted.stdout)["deleted"] is True

    db_put = run("put", str(path), "--key", "b", "--vector", "[0,0,0,1]")
    assert db_put.returncode == 0, db_put.stderr
    batch = run("delete-many", str(path), "--keys", '["b","x"]', "--json")
    assert batch.returncode == 0, batch.stderr
    assert json.loads(batch.stdout)["deleted"] == 1
    human = run("delete-many", str(path), "--keys", "[]")
    assert human.returncode == 0, human.stderr
    assert "deleted 0 records" in human.stdout


def test_conditional_cli_validation(tmp_path):
    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, auto_flush=False):
        pass
    for args in (
        ["delete-many", str(path), "--keys", "{"],
        ["delete-many", str(path), "--keys", '{"a":1}'],
        ["delete-if", str(path), "--key", "a"],
        ["compare-and-set", str(path), "--key", "a", "--vector", "[1,0,0]"],
    ):
        proc = subprocess.run(
            [sys.executable, "-m", "mycelium", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 2, (args, proc.stdout, proc.stderr)
