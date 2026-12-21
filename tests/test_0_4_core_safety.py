"""T259-CORE: owned records, strict JSON equality, restore recovery, and capability guards."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pytest

from mycelium import MyceliumDB, PayloadNotJSONError, Transaction
from mycelium.jsonutil import clone_payload, json_equal
from mycelium.store import MyceliumKV


def _open(path: Path, **options):
    defaults = dict(
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    defaults.update(options)
    return MyceliumDB.open(path, **defaults)


def _assert_stored(db: MyceliumDB) -> None:
    vector, payload = db.get("a")
    assert vector.tolist() == [1.0, 0.0, 0.0, 0.0]
    assert payload == {"g": 1, "nested": {"x": [1, 2]}}


def test_clone_payload_and_strict_json_equality():
    payload = {"a": [1, {"b": (2, 3)}], "flag": True, "nothing": None}
    cloned = clone_payload(payload)
    assert cloned == {"a": [1, {"b": [2, 3]}], "flag": True, "nothing": None}
    payload["a"][1]["b"] = (9,)
    cloned["a"][0] = 99
    assert payload["a"][0] == 1

    assert json_equal({"a": 1, "b": [True, None]}, {"b": [True, None], "a": 1.0})
    assert json_equal([1, 2], (1.0, 2))
    assert not json_equal(True, 1)
    assert not json_equal(False, 0)
    assert not json_equal({"a": 1}, {"a": True})
    assert not json_equal([1], [1, 2])

    circular = {}
    circular["self"] = circular
    with pytest.raises(PayloadNotJSONError, match="circular"):
        clone_payload(circular)


def test_clone_payload_fast_path_keeps_validation_and_subclasses():
    class CustomDict(dict):
        pass

    class CustomList(list):
        pass

    class CustomInt(int):
        pass

    payload = {
        "n": 1,
        "f": 1.5,
        "s": "x",
        "ok": True,
        "none": None,
        "nested": {"items": [1, (2, 3)]},
    }
    cloned = clone_payload(payload)
    assert cloned == {
        "n": 1,
        "f": 1.5,
        "s": "x",
        "ok": True,
        "none": None,
        "nested": {"items": [1, [2, 3]]},
    }
    assert cloned is not payload
    assert cloned["nested"] is not payload["nested"]
    with pytest.raises(
        PayloadNotJSONError,
        match=r"payload\.nested\.items\[0\] is not a finite JSON number",
    ):
        clone_payload({"nested": {"items": [float("nan")]}})
    assert clone_payload(CustomDict(a=CustomList([CustomInt(2)]))) == {"a": [2]}


def test_put_owns_vector_payload_and_index_stays_consistent(tmp_path):
    with _open(tmp_path / "owned.npz") as db:
        vector = np.array([1, 0, 0, 0], dtype=np.float32)
        payload = {"g": 1, "nested": {"x": [1, 2]}}
        db.put("a", vector, payload)
        vector[:] = 0
        payload["g"] = 2
        payload["nested"]["x"].append(3)
        _assert_stored(db)

        db.build_payload_index()
        assert db.count({"g": 1}) == 1
        assert db.count({"g": 2}) == 0

        # Every public read returns an owned payload copy.
        _, first = db.get("a")
        first["g"] = 99
        first["nested"]["x"].append(99)
        _assert_stored(db)
        db.get_many(["a"])[0].payload["g"] = 98
        _assert_stored(db)
        {key: payload for key, _, payload in db.items()}["a"]["g"] = 97
        _assert_stored(db)
        db.store.payload_for_key("a")["g"] = 96
        _assert_stored(db)
        dict(db.store.iter_payloads())["a"]["g"] = 95
        _assert_stored(db)
        page = db.scan(limit=10)
        page.items[0].payload["g"] = 94
        _assert_stored(db)
        view_page = db.scan_view().page(limit=10)
        view_page.items[0].payload["g"] = 93
        _assert_stored(db)
        hit = db.search(np.array([1, 0, 0, 0]), k=1)[0]
        assert hit.key == "a"
        hit.payload["g"] = 92
        _assert_stored(db)

        # Returned vectors are copies too.
        read_vector, _ = db.get("a")
        read_vector[:] = 7
        _assert_stored(db)

        assert db.verify()["ok"] is True
        assert db.verify()["payload_index_ok"] is True


def test_put_many_and_write_batch_own_inputs(tmp_path):
    with _open(tmp_path / "batch.npz") as db:
        vectors = np.array(
            [[1, 0, 0, 0], [0, 1, 0, 0]], dtype=np.float32
        )
        payloads = [{"g": 1}, {"g": 2}]
        db.put_many(["a", "b"], vectors, payloads)
        vectors[:] = 0
        payloads[0]["g"] = 99
        assert db.get("a")[0].tolist() == [1, 0, 0, 0]
        assert db.get("a")[1] == {"g": 1}
        assert db.get("b")[0].tolist() == [0, 1, 0, 0]

        op_vector = np.array([0, 0, 1, 0], dtype=np.float64)
        op_payload = {"g": 3, "nested": {"x": 1}}
        db.write_batch(
            [
                {
                    "op": "put",
                    "key": "c",
                    "vector": op_vector,
                    "payload": op_payload,
                }
            ]
        )
        op_vector[:] = 5
        op_payload["g"] = 30
        op_payload["nested"]["x"] = 2
        assert db.get("c")[0].tolist() == [0, 0, 1, 0]
        assert db.get("c")[1] == {"g": 3, "nested": {"x": 1}}


def test_query_does_not_set_vector_dtype():
    store = MyceliumKV(4, log=False, auto_flush=False, fsync=False)
    assert store.vector_dtype is None
    store._vector([1, 2, 3, 4], learn_dtype=False)
    assert store.vector_dtype is None
    store._vector([1, 2, 3, 4], learn_dtype=True, copy=True)
    assert store.vector_dtype == np.dtype(np.float64)


def _index_only_db(tmp_path: Path):
    store = MyceliumKV(4, compact=False, log=False, auto_flush=False, fsync=False)
    store.put("a", [1, 0, 0, 0], {"g": 1})
    store.vectors_loaded = False
    store._vectors = []
    db = MyceliumDB.__new__(MyceliumDB)
    db.path = tmp_path / "index-only.npz"
    db.store = store
    db.dim = 4
    db.space = None
    db.readonly = True
    db.portable = False
    db._closed = False
    db._lock = None
    db._wal_repair = None
    db._repair_acknowledged = False
    db.change_feed = None
    return db


def test_load_vectors_false_capability_guards(tmp_path):
    db = _index_only_db(tmp_path)
    report = db.verify()
    assert report["ok"] is True
    assert report["vectors_ok"] is None
    assert report["payload_index_ok"] is None

    with pytest.raises(ValueError, match="load_vectors"):
        db.store.get("a")
    with pytest.raises(ValueError, match="load_vectors"):
        db.store.get_many(["a"])
    with pytest.raises(ValueError, match="load_vectors"):
        db.store.vector_for_key("a")
    with pytest.raises(ValueError, match="load_vectors"):
        list(db.store.items())
    with pytest.raises(ValueError, match="load_vectors"):
        db.scan(include_vectors=True)
    with pytest.raises(ValueError, match="load_vectors"):
        db.scan_view(include_vectors=True)
    # Payload-only paths still work.
    page = db.scan(limit=10)
    assert page.items[0].payload == {"g": 1}


def test_verify_reports_stale_payload_index(tmp_path):
    with _open(tmp_path / "index.npz") as db:
        db.put("a", [1, 0, 0, 0], {"g": 1})
        db.build_payload_index()
        assert db.verify()["ok"] is True
        db.store._payload_index._values.clear()
        report = db.verify()
        assert report["ok"] is False
        assert report["payload_index_ok"] is False
        assert any("payload index" in issue for issue in report["issues"])


def _prepare_restore_case(tmp_path: Path):
    backup = tmp_path / "backup.npz"
    with _open(backup) as db:
        db.put("from_backup", [1, 1, 1, 1], {"source": "backup"})
    target = tmp_path / "target.npz"
    with _open(target) as db:
        db.put("old", [2, 2, 2, 2], {"source": "old"})
        db.flush()
    store = MyceliumKV.load(target, auto_flush=False, fsync=False)
    store.put("acked_old", [3, 3, 3, 3], {"source": "wal"})
    wal = Path(f"{target}.wal")
    assert wal.stat().st_size > 0
    return backup, target, wal


def _write_marker(target: Path, backup: Path, saved_target: str | None, saved_wal: str | None):
    marker = target.with_name(f".{target.name}.restore")
    meta = {
        "version": 1,
        "target": target.name,
        "new_sha256": hashlib.sha256(backup.read_bytes()).hexdigest(),
        "saved_target": saved_target,
        "saved_wal": saved_wal,
        "pid": 424242,
    }
    marker.write_text(json.dumps(meta), encoding="utf-8")
    return marker


def test_restore_crash_before_replace_recovers_old_snapshot_and_wal(tmp_path):
    backup, target, wal = _prepare_restore_case(tmp_path)
    saved_target = f".{target.name}.target-restore-1-a"
    saved_wal = f".{target.name}.wal-restore-1-a"
    os.replace(target, target.parent / saved_target)
    os.replace(wal, target.parent / saved_wal)
    marker = _write_marker(target, backup, saved_target, saved_wal)

    with MyceliumDB.open(target, readonly=True) as db:
        assert sorted(db.keys()) == ["acked_old", "old"]
        assert "from_backup" not in db.keys()

    assert not marker.exists()
    assert not (target.parent / saved_target).exists()
    assert not (target.parent / saved_wal).exists()
    assert wal.exists()


def test_restore_crash_after_replace_commits_backup_and_discards_old_wal(tmp_path):
    backup, target, wal = _prepare_restore_case(tmp_path)
    saved_target = f".{target.name}.target-restore-1-b"
    saved_wal = f".{target.name}.wal-restore-1-b"
    os.replace(target, target.parent / saved_target)
    os.replace(wal, target.parent / saved_wal)
    target.write_bytes(backup.read_bytes())
    marker = _write_marker(target, backup, saved_target, saved_wal)

    with MyceliumDB.open(target, readonly=True) as db:
        assert db.keys() == ["from_backup"]
        assert "acked_old" not in db.keys()

    assert not marker.exists()
    assert not (target.parent / saved_target).exists()
    assert not (target.parent / saved_wal).exists()
    assert not wal.exists()


def test_restore_marker_written_before_moves_leaves_old_state(tmp_path):
    backup, target, wal = _prepare_restore_case(tmp_path)
    before = target.read_bytes()
    marker = _write_marker(
        target,
        backup,
        f".{target.name}.target-restore-1-c",
        f".{target.name}.wal-restore-1-c",
    )

    with MyceliumDB.open(target, readonly=True) as db:
        assert sorted(db.keys()) == ["acked_old", "old"]

    assert not marker.exists()
    assert target.read_bytes() == before
    assert wal.exists()


def test_normal_restore_removes_old_wal_and_marker(tmp_path):
    backup, target, wal = _prepare_restore_case(tmp_path)
    restored = MyceliumDB.restore(backup, target, overwrite=True)
    try:
        assert restored.keys() == ["from_backup"]
        assert not wal.exists()
    finally:
        restored.close()
    leftovers = list(tmp_path.glob(f".{target.name}.*restore*"))
    assert leftovers == []


def test_transaction_put_many_is_atomic_and_materializes_generators(tmp_path):
    with _open(tmp_path / "tx.npz") as db:
        tx = db.transaction()
        tx.put_many(
            (key for key in ("a", "b")),
            (vector for vector in ([1, 0, 0, 0], [0, 1, 0, 0])),
            ({"g": value} for value in (1, 2)),
        )
        assert tx.get("a")[1] == {"g": 1}
        assert tx.get("b")[1] == {"g": 2}
        tx.rollback()

        tx = db.transaction()
        with pytest.raises(ValueError):
            tx.put_many(
                ["ok", "bad"],
                [[1, 0, 0, 0], [1, 0]],
                [{"g": 1}, {"g": 2}],
            )
        assert "ok" not in tx
        with pytest.raises(PayloadNotJSONError):
            tx.put_many(
                ["ok", "bad"],
                [[1, 0, 0, 0], [0, 1, 0, 0]],
                [{"g": 1}, {"g": float("nan")}],
            )
        assert "ok" not in tx
        tx.rollback()


def test_transaction_owns_staged_values_and_savepoints(tmp_path):
    with _open(tmp_path / "tx_owned.npz") as db:
        tx = db.transaction()
        vector = np.array([1, 0, 0, 0], dtype=float)
        payload = {"g": 1, "nested": {"x": [1]}}
        tx.put("a", vector, payload)
        vector[:] = 0
        payload["g"] = 2
        payload["nested"]["x"].append(2)
        staged_vector, staged_payload = tx.get("a")
        assert staged_vector.tolist() == [1, 0, 0, 0]
        assert staged_payload == {"g": 1, "nested": {"x": [1]}}
        staged_vector[:] = 9
        staged_payload["nested"]["x"].append(9)
        assert tx.get("a")[0].tolist() == [1, 0, 0, 0]
        assert tx.get("a")[1] == {"g": 1, "nested": {"x": [1]}}

        tx.savepoint("s1")
        tx.put("a", [0, 1, 0, 0], {"g": 2, "nested": {"x": [2]}})
        tx.rollback_to_savepoint("s1")
        assert tx.get("a")[0].tolist() == [1, 0, 0, 0]
        assert tx.get("a")[1] == {"g": 1, "nested": {"x": [1]}}
        tx.commit()

        assert db.get("a")[1] == {"g": 1, "nested": {"x": [1]}}


def test_transaction_search_overlay_matches_local_search(tmp_path):
    with _open(tmp_path / "tx_search.npz") as db:
        db.put("old", [0, 0, 0, 1], {"g": 0})
        tx = db.transaction()
        tx.put("a", [1, 0, 0, 0], {"g": 1})
        tx.put("b", [0, 1, 0, 0], {"g": 2})
        tx.delete("old")
        hits = tx.search([1, 0, 0, 0], k=2)
        assert [hit.key for hit in hits] == ["a", "b"]
        assert hits[0].distance == pytest.approx(0.0)
        assert hits[1].distance == pytest.approx(2.0)
        filtered = tx.search([1, 0, 0, 0], k=2, where={"g": {"$gte": 2}})
        assert [hit.key for hit in filtered] == ["b"]
        hits[0].payload["g"] = 99
        assert tx.get("a")[1] == {"g": 1}
        tx.commit()
        assert db.search([1, 0, 0, 0], k=2)[0].key == "a"
