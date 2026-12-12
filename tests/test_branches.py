import json
from pathlib import Path

import pytest

from mycelium import BranchStore, MyceliumDB


def open_db(tmp_path):
    return MyceliumDB.open(
        tmp_path / "db.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def test_branch_list_log_and_checkout(tmp_path):
    db = open_db(tmp_path)
    db.put("a", [1, 0, 0, 0], {"n": 1})
    main = db.branch("main", "first")
    assert main["count"] == 1
    assert main["parent"] is None
    db.put("b", [0, 1, 0, 0], {"n": 2})
    feature = db.branch("feature", "second")
    assert feature["count"] == 2
    assert feature["parent"] == "main"
    store = db.branch_store()
    assert [entry["name"] for entry in store.list()] == ["feature", "main"]
    assert [entry["name"] for entry in store.log("feature")] == ["feature", "main"]
    db.close()

    restored = store.checkout("main", tmp_path / "restored.npz")
    try:
        assert len(restored) == 1
        assert restored.get("a")[1] == {"n": 1}
        with pytest.raises(KeyError):
            restored.get("b")
        restored.put("c", [0, 0, 1, 0], {"n": 3})
        assert len(restored) == 2
    finally:
        restored.close()
    assert store.head() == "main"


def test_branch_errors_and_delete(tmp_path):
    db = open_db(tmp_path)
    db.put("a", [1, 0, 0, 0], {"n": 1})
    store = db.branch_store()
    store.create("main")
    with pytest.raises(FileExistsError):
        store.create("main")
    with pytest.raises(ValueError, match="invalid branch name"):
        store.create("../escape")
    with pytest.raises(KeyError, match="parent"):
        store.create("child", parent="missing")
    with pytest.raises(ValueError, match="HEAD"):
        store.delete("main")
    store.delete("main", force=True)
    assert store.list() == []
    assert store.head() is None
    db.close()


def test_branch_checksum_and_gc(tmp_path):
    db = open_db(tmp_path)
    for index in range(4):
        db.put(f"k{index}", [index, 0, 0, 0], {"n": index})
        db.branch(f"b{index}")
    store = db.branch_store()
    assert len(store.list()) == 4
    result = store.gc(keep=1)
    assert len(result["removed"]) == 2
    assert store.head() in result["kept"]
    db.close()

    path = tmp_path / "db.npz.branches" / "branches" / "b3" / "snapshot.myc"
    path.write_bytes(path.read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="checksum"):
        store.get("b3")


def test_branch_cli(tmp_path):
    from tests.test_cli import run_json

    db_path = tmp_path / "cli.npz"
    db = MyceliumDB.open(
        db_path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put("a", [1, 0, 0, 0], {"n": 1})
    db.close()
    created = run_json(
        "branch", db_path, "main", "--message", "first", cwd=tmp_path
    )
    assert created["branch"]["name"] == "main"
    listed = run_json("branches", db_path, cwd=tmp_path)
    assert listed["count"] == 1
    assert listed["head"] == "main"
    log = run_json("branch-log", db_path, cwd=tmp_path)
    assert [entry["name"] for entry in log["branches"]] == ["main"]
    target = tmp_path / "checked-out.npz"
    checked = run_json(
        "branch-checkout", db_path, "main", target, cwd=tmp_path
    )
    assert checked["count"] == 1
    assert target.exists()
    deleted = run_json("branch-delete", db_path, "main", "--force", cwd=tmp_path)
    assert deleted["branch"]["name"] == "main"
