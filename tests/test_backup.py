import json

import pytest

from mycelium import MyceliumDB
from mycelium.backup import BackupStore


def open_db(path, readonly=False):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        readonly=readonly,
    )


def test_backup_verify_restore_and_prune(tmp_path):
    db = open_db(tmp_path / "source.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        store = db.backup_store()
        first = store.create("first", message="one")
        assert first["count"] == 1
        db.put("b", [0, 1, 0, 0], {"v": 2})
        second = store.create("second")
        assert second["count"] == 2
        assert [entry["name"] for entry in store.list()] == ["first", "second"]
        assert store.verify("first")["ok"] is True

        restored = store.restore("first", tmp_path / "restored.npz")
        try:
            assert restored.keys() == ["a"]
            assert restored.get("a")[1] == {"v": 1}
        finally:
            restored.close()

        with pytest.raises(ValueError, match="non-negative integer"):
            store.prune(keep=1.5)
        pruned = store.prune(keep=1)
        assert pruned["kept"] == ["second"]
        assert pruned["removed"] == ["first"]
        assert [entry["name"] for entry in store.list()] == ["second"]
    finally:
        db.close()


def test_backup_tamper_and_invalid_name(tmp_path):
    db = open_db(tmp_path / "source.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        store = db.backup_store()
        store.create("good")
        snapshot = store.root / "backups" / "good" / "snapshot.myc"
        data = bytearray(snapshot.read_bytes())
        data[-1] ^= 1
        snapshot.write_bytes(data)
        with pytest.raises(ValueError, match="checksum"):
            store.verify("good")
        with pytest.raises(ValueError, match="invalid backup name"):
            store.create("../escape")
        with pytest.raises(KeyError, match="does not exist"):
            store.get("missing")
    finally:
        db.close()


def test_backup_cli(tmp_path):
    from tests.test_cli import run_json

    db = open_db(tmp_path / "source.npz")
    db.put("a", [1, 0, 0, 0], {"v": 1})
    db.close()

    created = run_json("backup-snapshot", db.path, "--name", "snap", cwd=tmp_path)
    assert created["backup"]["name"] == "snap"
    listed = run_json("backups", db.path, cwd=tmp_path)
    assert [entry["name"] for entry in listed["backups"]] == ["snap"]
    verified = run_json("backup-verify", db.path, "snap", cwd=tmp_path)
    assert verified["ok"] is True
    restored = run_json(
        "backup-restore", db.path, "snap", tmp_path / "restored.npz", cwd=tmp_path
    )
    assert restored["target"] == str(tmp_path / "restored.npz")
    check = open_db(tmp_path / "restored.npz", readonly=True)
    try:
        assert check.get("a")[1] == {"v": 1}
    finally:
        check.close()
    deleted = run_json("backup-delete", db.path, "snap", cwd=tmp_path)
    assert deleted["name"] == "snap"
    assert run_json("backups", db.path, cwd=tmp_path)["backups"] == []


def test_backup_manifest_cannot_escape_its_directory(tmp_path):
    db = open_db(tmp_path / "source.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"v": 1})
        store = db.backup_store()
        store.create("good")
        manifest_path = store.root / "backups" / "good" / "backup.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["snapshot"] = "../../outside.myc"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="unsafe snapshot path"):
            store.get("good")
    finally:
        db.close()
