import hashlib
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


def test_branch_rejects_symlinked_artifacts(tmp_path):
    store = BranchStore(tmp_path)
    directory = tmp_path / "branches" / "evil"
    directory.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside")
    try:
        (directory / "snapshot.myc").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not supported on this platform")
    (directory / "branch.json").write_text(
        json.dumps(
            {
                "format": "mycelium-branch@1",
                "name": "evil",
                "snapshot": "snapshot.myc",
                "sha256": hashlib.sha256(b"outside").hexdigest(),
                "created": "2026-01-01T00:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="symlink"):
        store.get("evil")

    linked = tmp_path / "branches" / "linked"
    linked.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        store.get("linked")

    manifest_link = tmp_path / "branches" / "manifest-link"
    manifest_link.mkdir()
    (manifest_link / "branch.json").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        store.get("manifest-link")

    (tmp_path / "HEAD").symlink_to(outside)
    with pytest.raises(ValueError, match="symlink"):
        store.head()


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
    with pytest.raises(ValueError, match="non-negative integer"):
        store.gc(keep=True)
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


def test_branch_diff_and_merge(tmp_path):
    db = open_db(tmp_path)
    db.put("a", [1, 0, 0, 0], {"n": 1})
    store = db.branch_store()
    store.create("base")
    db.put("b", [0, 1, 0, 0], {"n": 2})
    store.create("left")
    db.close()

    right_db = store.checkout("base", tmp_path / "right-work.npz")
    right_db.put("c", [0, 0, 1, 0], {"n": 3})
    right_db.branch_store(root=store.root).create("right", parent="base")
    right_db.close()

    diff = store.diff("left", "right")
    assert diff["added"] == ["c"]
    assert diff["removed"] == ["b"]
    assert diff["changed"] == []

    merged = store.merge("base", "left", "right", "merged", message="combine")
    assert merged["conflicts"] == []
    assert merged["applied"] == 3
    assert merged["branch"]["parents"] == ["left", "right"]

    restored = store.checkout("merged", tmp_path / "merged-work.npz")
    try:
        assert restored.keys() == ["a", "b", "c"]
        assert restored.get("c")[1] == {"n": 3}
    finally:
        restored.close()


def test_branch_merge_conflicts_and_resolution(tmp_path):
    db = open_db(tmp_path)
    db.put("a", [1, 0, 0, 0], {"n": 1})
    store = db.branch_store()
    store.create("base")
    db.close()

    left = store.checkout("base", tmp_path / "left-work.npz")
    left.put("a", [1, 0, 0, 0], {"n": 2})
    left.branch_store(root=store.root).create("left", parent="base")
    left.close()

    right = store.checkout("base", tmp_path / "right-work.npz")
    right.put("a", [1, 0, 0, 0], {"n": 3})
    right.branch_store(root=store.root).create("right", parent="base")
    right.close()

    from mycelium.branches import MergeConflict

    with pytest.raises(MergeConflict) as caught:
        store.merge("base", "left", "right", "conflict")
    assert caught.value.conflicts[0]["key"] == "a"

    resolved = store.merge(
        "base", "left", "right", "resolved", strategy="left"
    )
    assert resolved["conflicts"][0]["key"] == "a"
    restored = store.checkout("resolved", tmp_path / "resolved-work.npz")
    try:
        assert restored.get("a")[1] == {"n": 2}
    finally:
        restored.close()


def test_branch_diff_merge_cli(tmp_path):
    from tests.test_cli import run_json

    db_path = tmp_path / "cli-merge.npz"
    db = MyceliumDB.open(
        db_path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put("a", [1, 0, 0, 0], {"n": 1})
    store = db.branch_store()
    store.create("base")
    db.put("b", [0, 1, 0, 0], {"n": 2})
    store.create("left")
    db.close()
    right = store.checkout("base", tmp_path / "right.npz")
    right.put("c", [0, 0, 1, 0], {"n": 3})
    right.branch_store(root=store.root).create("right", parent="base")
    right.close()

    diff = run_json("branch-diff", db_path, "left", "right", cwd=tmp_path)
    assert diff["counts"]["added"] == 1
    merged = run_json(
        "branch-merge", db_path, "base", "left", "right", "merged", cwd=tmp_path
    )
    assert merged["branch"]["name"] == "merged"
    assert merged["applied"] == 3


def test_branch_rejects_unsafe_parent_and_snapshot_paths(tmp_path):
    db = open_db(tmp_path)
    try:
        db.put("a", [1, 0, 0, 0], {"n": 1})
        store = db.branch_store()
        store.create("main")
        with pytest.raises(ValueError, match="invalid branch name"):
            store.create("child", parent="../escape")
        manifest_path = store.root / "branches" / "main" / "branch.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["snapshot"] = "../../outside.myc"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="unsafe snapshot path"):
            store.get("main")
    finally:
        db.close()
