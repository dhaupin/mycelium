"""T262-REL-7QSB7: 0.4.0 durability and consistency regressions."""

from __future__ import annotations

import binascii
import builtins
import errno
import json
import os
import struct
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from mycelium import BranchStore, ChangeFeed, MyceliumDB
from mycelium.backup import BackupStore
from mycelium.jsonutil import PayloadNotJSONError
from mycelium.portable import export_snapshot
from mycelium.portable_reader import load_portable
from mycelium.replication import _iter_records, compare
from mycelium.store import MyceliumKV
from mycelium.store.delta import (
    DeltaRecord,
    append_delta,
    read_delta,
)
from mycelium.store.locking import FileLock


def _open_db(path, *, space=None, **kwargs):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        space=space,
        **kwargs,
    )


def _portable(tmp_path):
    rng = np.random.default_rng(7)
    store = MyceliumKV(
        16,
        compact=True,
        path=tmp_path / "base.npz",
        auto_flush=False,
        fsync=False,
    )
    store.put_many(
        [f"k{index}" for index in range(2)],
        rng.normal(size=(2, 16)),
        [{"n": index} for index in range(2)],
    )
    store.save()
    output = tmp_path / "base.mycs"
    export_snapshot(store.path, output, fsync=False)
    return output


def test_delta_append_write_and_fsync_failures_roll_back(tmp_path, monkeypatch):
    path = tmp_path / "journal.delta"
    first = DeltaRecord(
        op=1,
        key="a",
        vector=np.array([1.0, 0.0], dtype="<f4"),
        payload={"n": 1},
    )
    append_delta(path, [first], fsync=False)
    original = path.read_bytes()
    second = DeltaRecord(
        op=1,
        key="b",
        vector=np.array([0.0, 1.0], dtype="<f4"),
        payload={"n": 2},
    )

    real_write = os.write
    calls = {"count": 0}

    def partial_write(descriptor, data):
        calls["count"] += 1
        real_write(descriptor, data[:5])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "write", partial_write)
    with pytest.raises(OSError):
        append_delta(path, [second], fsync=False)
    monkeypatch.undo()
    assert calls["count"] == 1
    assert path.read_bytes() == original
    assert [record.key for record in read_delta(path).records] == ["a"]

    real_fsync = os.fsync

    def failing_fsync(_descriptor):
        raise OSError(errno.EIO, "simulated fsync failure")

    monkeypatch.setattr(os, "fsync", failing_fsync)
    with pytest.raises(OSError):
        append_delta(path, [second], fsync=True)
    monkeypatch.setattr(os, "fsync", real_fsync)
    assert path.read_bytes() == original
    assert [record.key for record in read_delta(path).records] == ["a"]

    append_delta(path, [second], fsync=False)
    assert [record.key for record in read_delta(path).records] == ["a", "b"]


def test_delta_new_file_failure_leaves_a_retryable_journal(tmp_path, monkeypatch):
    path = tmp_path / "new.delta"
    record = DeltaRecord(
        op=1,
        key="a",
        vector=np.array([1.0, 2.0], dtype="<f4"),
        payload={"ok": True},
    )
    real_write = os.write

    def partial_write(descriptor, data):
        real_write(descriptor, data[:3])
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "write", partial_write)
    with pytest.raises(OSError):
        append_delta(path, [record], fsync=False)
    monkeypatch.undo()
    assert path.exists()
    assert path.stat().st_size == 0
    assert read_delta(path).records == ()
    append_delta(path, [record], fsync=False)
    assert [item.key for item in read_delta(path).records] == ["a"]


def test_delta_encode_and_read_reject_invalid_payloads(tmp_path):
    path = tmp_path / "bad.delta"
    bad = DeltaRecord(op=1, key="a", vector=np.array([1.0]), payload={1: "one"})
    with pytest.raises(PayloadNotJSONError):
        append_delta(path, [bad], fsync=False)
    assert not path.exists()

    nan = DeltaRecord(
        op=1, key="a", vector=np.array([1.0]), payload={"n": float("nan")}
    )
    with pytest.raises(PayloadNotJSONError):
        append_delta(path, [nan], fsync=False)

    # A hand-built journal with non-finite JSON must fail on read too.
    from mycelium.store.delta import MAGIC

    key_bytes = b"a"
    payload_bytes = b'{"n":NaN}'
    vector_bytes = np.array([1.0], dtype="<f4").tobytes()
    body = (
        struct.pack("<BHII", 1, len(key_bytes), len(payload_bytes), 1)
        + key_bytes
        + payload_bytes
        + vector_bytes
    )
    frame = body + struct.pack("<I", binascii.crc32(body) & 0xFFFFFFFF)
    path.write_bytes(MAGIC + frame)
    with pytest.raises(ValueError, match="non-finite"):
        read_delta(path)


def test_changefeed_append_fsync_failure_rolls_back(tmp_path, monkeypatch):
    path = tmp_path / "feed.jsonl"
    feed = ChangeFeed(path, fsync=True)
    feed.append([{"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {"n": 1}}])
    original = path.read_bytes()

    def fail_fsync(_descriptor):
        raise OSError(errno.ENOSPC, "simulated fsync failure")

    monkeypatch.setattr("mycelium.changefeed.os.fsync", fail_fsync)
    with pytest.raises(OSError):
        feed.append(
            [{"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"n": 2}}]
        )
    monkeypatch.undo()
    assert path.read_bytes() == original
    assert [record["seq"] for record in feed.read()] == [1]

    records = feed.append(
        [{"op": "put", "key": "b", "vector": [0, 1, 0, 0], "payload": {"n": 2}}]
    )
    assert [record["seq"] for record in records] == [2]
    assert [record["key"] for record in feed.read()] == ["a", "b"]


def test_changefeed_rejects_non_json_payload(tmp_path):
    feed = ChangeFeed(tmp_path / "feed.jsonl", fsync=False)
    with pytest.raises(PayloadNotJSONError):
        feed.append(
            [{"op": "put", "key": "a", "vector": [1, 0, 0, 0], "payload": {1: "x"}}]
        )
    assert not feed.path.exists()


def test_portable_append_rejects_invalid_payloads_and_returns_copies(tmp_path):
    output = _portable(tmp_path)
    snapshot = load_portable(output)
    for bad in ({1: "one"}, {"n": float("nan")}):
        with pytest.raises(PayloadNotJSONError):
            snapshot.append(
                [{"key": "new", "vector": np.zeros(16), "payload": bad}],
                fsync=False,
            )
    assert not Path(f"{output}.delta").exists()

    circular = {}
    circular["self"] = circular
    with pytest.raises(PayloadNotJSONError):
        snapshot.append(
            [{"key": "new", "vector": np.zeros(16), "payload": circular}],
            fsync=False,
        )

    snapshot.append(
        [
            {
                "key": "new",
                "vector": np.ones(16),
                "payload": {"nested": {"n": 1}},
            }
        ],
        fsync=False,
    )
    vector, payload = snapshot.get("new")
    payload["nested"]["n"] = 99
    assert snapshot.get("new")[1]["nested"]["n"] == 1
    payloads = {key: payload for key, _, payload in snapshot.items()}
    payloads["new"]["nested"]["n"] = 77
    assert snapshot.get("new")[1]["nested"]["n"] == 1
    hit = snapshot.nearest(np.ones(16), 1)[0]
    hit.payload["nested"]["n"] = 55
    assert snapshot.get("new")[1]["nested"]["n"] == 1


def test_replication_and_branch_diff_treat_bool_and_int_payloads_as_different(
    tmp_path,
):
    source = _open_db(tmp_path / "source.npz")
    target = _open_db(tmp_path / "target.npz")
    try:
        source.put("flag", [1, 0, 0, 0], {"flag": True})
        target.put("flag", [1, 0, 0, 0], {"flag": 1})
        diff = compare(source, target)
        assert [item[0] for item in diff.to_write] == ["flag"]
        assert diff.same == 0
    finally:
        source.close()
        target.close()

    db = _open_db(tmp_path / "branch-source.npz")
    try:
        db.put("flag", [1, 0, 0, 0], {"flag": True})
        store = db.branch_store()
        store.create("base")
        left = store.checkout("base", tmp_path / "left.npz")
        left.put("flag", [1, 0, 0, 0], {"flag": 1})
        left.branch_store(root=store.root).create("left", parent="base")
        left.close()
        result = store.diff("base", "left")
        assert result["changed"] == [
            {"key": "flag", "vector_changed": False, "payload_changed": True}
        ]
        merged = store.merge("base", "left", "base", "merged")
        assert merged["conflicts"] == []
        restored = store.checkout("merged", tmp_path / "merged.npz")
        try:
            assert restored.get("flag")[1] == {"flag": 1}
        finally:
            restored.close()
    finally:
        db.close()


def test_branch_manifest_records_and_enforces_space(tmp_path):
    db = _open_db(tmp_path / "spaced.npz", space="model-a")
    try:
        db.put("a", [1, 0, 0, 0], {"n": 1})
        store = db.branch_store()
        created = store.create("main")
        assert created["space"] == "model-a"
        other = tmp_path / "space-b.npz"
        second = _open_db(other, space="model-b")
        try:
            second.put("a", [1, 0, 0, 0], {"n": 1})
        finally:
            second.close()
        # Copy the branch directory and rewrite its manifest space to create a
        # readable but incompatible branch.
        import shutil

        directory = store.root / "branches" / "main"
        clone = store.root / "branches" / "other"
        shutil.copytree(directory, clone)
        manifest_path = clone / "branch.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["name"] = "other"
        manifest["space"] = "model-b"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ValueError, match="different vector spaces"):
            store.diff("main", "other")
        with pytest.raises(ValueError, match="different vector spaces"):
            store.merge("main", "main", "other", "merged")
    finally:
        db.close()

    restored = store.checkout("main", tmp_path / "checked-out.npz")
    try:
        assert restored.space == "model-a"
    finally:
        restored.close()


def test_replication_iter_records_fallback_works_without_include_vectors():
    class OldStore:
        dim = 2

        def __init__(self):
            self._records = {"a": (np.array([1.0, 0.0]), {"n": 1})}

        def __len__(self):
            return len(self._records)

        def scan(self, limit=100, after=None):
            keys = sorted(self._records)
            if after is not None:
                keys = [key for key in keys if key > after]
            items = [
                SimpleNamespace(
                    key=key,
                    payload=self._records[key][1],
                )
                for key in keys[:limit]
            ]
            return SimpleNamespace(
                items=items,
                has_more=len(keys) > limit,
                next_after=items[-1].key if len(keys) > limit else None,
            )

        def get(self, key):
            return self._records[key]

        def keys(self):
            return list(self._records)

    records = list(_iter_records(OldStore()))
    assert [key for key, _, _ in records] == ["a"]
    assert records[0][1].tolist() == [1.0, 0.0]
    assert records[0][2] == {"n": 1}


def test_backup_and_branch_writes_fsync_files_and_directories(tmp_path, monkeypatch):
    fsync_calls = []
    directory_calls = []
    real_fsync = os.fsync

    def record_fsync(descriptor):
        fsync_calls.append(descriptor)
        real_fsync(descriptor)

    def record_directory(path):
        directory_calls.append(Path(path))

    monkeypatch.setattr("mycelium.backup.os.fsync", record_fsync)
    monkeypatch.setattr(
        "mycelium.backup.fsync_directory", record_directory
    )
    db = _open_db(tmp_path / "fsync.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"n": 1})
        backups = BackupStore.for_db(db)
        backups.create("first")
        assert fsync_calls
        assert directory_calls
    finally:
        db.close()

    fsync_calls.clear()
    directory_calls.clear()
    monkeypatch.setattr("mycelium.branches.os.fsync", record_fsync)
    monkeypatch.setattr(
        "mycelium.branches.fsync_directory", record_directory
    )
    db = _open_db(tmp_path / "branch-fsync.npz")
    try:
        db.put("a", [1, 0, 0, 0], {"n": 1})
        branches = db.branch_store()
        branches.create("main")
        assert fsync_calls
        assert directory_calls
    finally:
        db.close()


def test_shared_reader_can_open_readonly_without_lock_sidecar(tmp_path, monkeypatch):
    if os.name == "nt":
        pytest.skip("POSIX flock semantics")

    lock_path = tmp_path / "missing.lock"
    real_open = builtins.open

    def fake_open(file, mode="r", *args, **kwargs):
        if Path(file) == lock_path and "a" in mode:
            raise PermissionError(errno.EACCES, "read-only medium")
        return real_open(file, mode, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", fake_open)
    lock = FileLock(lock_path).acquire(shared=True)
    try:
        assert lock.lockless is True
        assert lock.held is False
    finally:
        lock.release()
    monkeypatch.undo()
    assert not lock_path.exists()

    path = tmp_path / "db.npz"
    with MyceliumDB.open(path, dim=4, compact=False, log=False, fsync=False) as db:
        db.put("a", [1, 0, 0, 0], {"n": 1})
    sidecar = Path(f"{path}.lock")
    sidecar.unlink()
    directory = tmp_path
    directory.chmod(0o555)
    try:
        with MyceliumDB.open(path, readonly=True) as reader:
            assert reader.get("a")[1] == {"n": 1}
    finally:
        directory.chmod(0o755)
