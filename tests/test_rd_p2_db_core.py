"""Regression tests for DB core contracts."""

import io
import json
import os
import zipfile
from pathlib import Path

import numpy as np
import pytest

import mycelium.db as dbmod
from mycelium import MyceliumDB
from mycelium.changefeed import ChangeFeed
from mycelium.store import MyceliumKV
from mycelium.store.graph import GraphIndex


def _npy_bytes(array) -> bytes:
    buffer = io.BytesIO()
    np.lib.format.write_array(buffer, np.asanyarray(array), allow_pickle=False)
    return buffer.getvalue()


def _write_graph_snapshot(path: Path, keys=("a", "b")) -> None:
    meta = {
        "version": 1,
        "dim": 4,
        "count": len(keys),
        "keys": list(keys),
        "payloads": [{"key": key} for key in keys],
        "metric": "l2",
        "index": "graph",
        "index_mode": "graph",
        "index_resolved": "graph",
        "vector_dtype": "float32",
    }
    vectors = np.arange(len(keys) * 4, dtype=np.float32).reshape(len(keys), 4)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("meta.npy", _npy_bytes(np.array(json.dumps(meta))))
        archive.writestr(
            "index_meta.npy", _npy_bytes(np.array(json.dumps({"type": "graph"})))
        )
        archive.writestr("vectors.npy", _npy_bytes(vectors))
        archive.writestr(
            "idx_index_blob.npy",
            _npy_bytes(np.frombuffer(b"fake-graph-blob", dtype=np.uint8)),
        )


def _fake_graph(monkeypatch) -> None:
    def load_state(self, meta, arrays, vectors, payloads):
        self._length = len(payloads)
        self._payloads = list(payloads)
        self._index = object()
        return self

    def state_dict(self):
        return {
            "type": "graph",
            "m": 16,
            "ef_construction": 200,
            "ef_search": 128,
            "index_blob": np.frombuffer(b"fake-graph-blob", dtype=np.uint8),
        }

    monkeypatch.setattr(GraphIndex, "load_state", load_state)
    monkeypatch.setattr(GraphIndex, "state_dict", state_dict)


def test_flush_fsyncs_wal_truncate_when_fsync_enabled(tmp_path, monkeypatch):
    if not Path("/proc/self/fd").exists():
        pytest.skip("needs /proc/self/fd to identify fsync descriptors")
    import mycelium.store.kv as kv_module

    store = MyceliumKV(
        4, path=tmp_path / "s.npz", auto_flush=False, fsync=True
    )
    store.put("a", [1, 1, 1, 1])
    store.flush()
    store.put("b", [2, 2, 2, 2])
    wal = tmp_path / "s.npz.wal"
    assert wal.stat().st_size > 0

    fsynced = []
    real_fsync = os.fsync

    def recording_fsync(fd):
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            target = ""
        fsynced.append(target)
        return real_fsync(fd)

    monkeypatch.setattr(kv_module.os, "fsync", recording_fsync)
    store.flush()
    assert str(wal) in fsynced, f"WAL reset was not fsynced: {fsynced}"


def test_snapshot_compresslevel_controls_compression_and_is_not_an_array(tmp_path):
    sizes = {}
    for level in (0, 9):
        path = tmp_path / f"level-{level}.npz"
        store = MyceliumKV(
            64,
            path=path,
            auto_flush=False,
            fsync=False,
            snapshot_compresslevel=level,
        )
        store.put_many(
            [f"k{index}" for index in range(200)],
            np.zeros((200, 64), dtype=np.float32),
        )
        store.flush()
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
        assert "compresslevel.npy" not in names, names
        sizes[level] = path.stat().st_size
    assert sizes[0] > sizes[9] * 2, sizes


def test_index_only_graph_load_is_readonly_and_never_flushes_vectors_away(
    tmp_path, monkeypatch
):
    _fake_graph(monkeypatch)
    guard_path = tmp_path / "guard.npz"
    _write_graph_snapshot(guard_path)
    with pytest.raises(ValueError, match="load_vectors=False requires readonly"):
        MyceliumDB.open(guard_path, load_vectors=False)

    path = tmp_path / "direct.npz"
    _write_graph_snapshot(path)
    store = MyceliumKV.load(
        path, load_vectors=False, auto_flush=False, fsync=False
    )
    with pytest.raises(ValueError):
        store.flush()
    reopened = MyceliumKV.load(path, auto_flush=False, fsync=False)
    assert reopened.keys() == ["a", "b"]
    assert reopened.get("a")[0].tolist() == [0.0, 1.0, 2.0, 3.0]


def test_restore_crash_after_wal_move_keeps_target_wal_recoverable(
    tmp_path, monkeypatch
):
    backup = tmp_path / "backup.npz"
    with MyceliumDB.open(
        backup, dim=4, compact=False, auto_flush=False, fsync=False
    ) as db:
        db.put("from_backup", [1, 1, 1, 1])

    target = tmp_path / "target.npz"
    with MyceliumDB.open(
        target, dim=4, compact=False, auto_flush=False, fsync=False
    ) as db:
        db.put("old", [1, 1, 1, 1])
        db.flush()
    old_store = MyceliumKV.load(target, auto_flush=False, fsync=False)
    old_store.put("acked_old", [2, 2, 2, 2])
    wal = Path(f"{target}.wal")
    assert wal.stat().st_size > 0

    def crash(*args, **kwargs):
        raise SystemExit("simulated crash before snapshot replace")

    monkeypatch.setattr(dbmod, "_atomic_write_bytes", crash)
    with pytest.raises(SystemExit):
        MyceliumDB.restore(backup, target, overwrite=True)

    with MyceliumDB.open(target, dim=4, compact=False, readonly=True) as db:
        keys = db.keys()
    assert "acked_old" in keys, f"target WAL lost after restore crash: {keys}"


def test_changefeed_verify_detects_internal_sequence_gap_and_duplicate(tmp_path):
    feed = ChangeFeed(tmp_path / "db.changes", fsync=False)
    records = [
        {"seq": 1, "op": "put", "key": "a", "vector": [1.0], "payload": None},
        {"seq": 3, "op": "put", "key": "b", "vector": [1.0], "payload": None},
        {"seq": 3, "op": "put", "key": "c", "vector": [1.0], "payload": None},
    ]
    feed.path.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )
    report = feed.verify()
    assert report["ok"] is False, report
    assert any("sequence" in error for error in report["errors"]), report


def test_space_override_persists_after_close(tmp_path):
    path = tmp_path / "space.npz"
    with MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, fsync=False
    ) as db:
        db.put("a", [1, 0, 0, 0])
    with MyceliumDB.open(
        path, space="space-x", compact=False, auto_flush=False, fsync=False
    ):
        pass
    with MyceliumDB.open(path, readonly=True) as db:
        assert db.space == "space-x"


def test_branch_diff_does_not_write_lock_into_immutable_branch_dir(tmp_path):
    if os.name == "nt":
        pytest.skip("POSIX read-only directory semantics")
    path = tmp_path / "db.npz"
    with MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, fsync=False
    ) as db:
        db.put("a", [1, 1, 1, 1])
    branch_root = tmp_path / "branch-store"
    with MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, fsync=False
    ) as db:
        db.branch("one", root=branch_root)
    branch_dir = branch_root / "branches" / "one"
    assert not (branch_dir / "snapshot.myc.lock").exists()
    branch_dir.chmod(0o555)
    try:
        with MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, fsync=False
        ) as db:
            result = db.branch_store(root=branch_root).diff("one", "one")
        assert result["counts"]["left"] == 1
        assert not (branch_dir / "snapshot.myc.lock").exists()
    finally:
        branch_dir.chmod(0o755)
