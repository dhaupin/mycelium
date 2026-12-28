"""Focused tests for the staged all-put transaction commit path."""

from __future__ import annotations

from pathlib import Path

from mycelium import MyceliumDB
from mycelium.store.wal import read_records


def _open(path, **kwargs):
    defaults = {
        "dim": 4,
        "compact": False,
        "auto_flush": False,
        "log": True,
        "fsync": False,
        "persist_index": False,
        "persist_q8": False,
    }
    defaults.update(kwargs)
    return MyceliumDB.open(path, **defaults)


def test_staged_put_batch_replaces_and_adds_with_payload_index(tmp_path):
    path = tmp_path / "staged.npz"
    with _open(path) as db:
        vector = [1.0, 0.0, 0.0, 0.0]
        for index in range(50):
            db.put(
                f"k{index:03d}",
                vector,
                {"v": index, "tag": f"old-{index % 5}"},
            )
        db.store.build_payload_index()
        tx = db.transaction()
        for index in range(25):
            tx.put(
                f"k{index:03d}",
                [0.0, 1.0, 0.0, 0.0],
                {"v": 1000 + index, "tag": "new"},
            )
        for index in range(50, 125):
            tx.put(
                f"k{index:03d}",
                [0.0, 0.0, 1.0, 0.0],
                {"v": 1000 + index, "tag": "new"},
            )
        result = tx.commit()
        assert (result.written, result.deleted, result.count) == (100, 0, 125)
        assert db.store.payload_candidates({"v": {"$gte": 1000}})
        before = sorted(db.store.payload_candidates({"v": {"$gte": 1000}}) or [])
        db.store._payload_index = None
        db.store.build_payload_index()
        after = sorted(db.store.payload_candidates({"v": {"$gte": 1000}}) or [])
        assert before == after
        assert len(before) == 100
        assert db.get("k000")[1] == {"v": 1000, "tag": "new"}
        assert db.get("k124")[1] == {"v": 1124, "tag": "new"}
        records = list(read_records(Path(f"{path}.wal")))
        assert records[-1]["op"] == "batch"
        assert len(records[-1]["items"]) == 100
    with _open(path) as db:
        assert len(db) == 125
        assert db.get("k049")[1] == {"v": 49, "tag": "old-4"}


def test_staged_put_batch_changed_hints_keep_payload_index_exact(tmp_path):
    with _open(tmp_path / "hints.npz") as db:
        for index in range(40):
            db.put(
                f"k{index:03d}",
                [1.0, 0.0, 0.0, 0.0],
                {"price": index, "name": f"item-{index}"},
            )
        db.store.build_payload_index()
        tx = db.transaction()
        for index in range(10):
            key = f"k{index:03d}"
            payload = db.get(key)[1]
            payload["price"] = 500 + index
            tx._stage_owned(
                key,
                [1.0, 0.0, 0.0, 0.0],
                payload,
                changed=("price",),
            )
        rows = [
            (
                "k020",
                [1.0, 0.0, 0.0, 0.0],
                {"price": 700, "name": "item-20"},
                ("price",),
            ),
        ]
        tx._stage_owned_many(rows)
        result = tx.commit()
        assert (result.written, result.deleted) == (11, 0)
        assert db.get("k000")[1]["price"] == 500
        assert db.get("k020")[1]["price"] == 700
        assert db.get("k030")[1]["price"] == 30
        before = sorted(db.store.payload_candidates({"price": {"$gte": 500}}) or [])
        db.store._payload_index = None
        db.store.build_payload_index()
        after = sorted(db.store.payload_candidates({"price": {"$gte": 500}}) or [])
        assert before == after
        assert len(before) == 11


def test_transaction_key_checker_cache_tracks_staged_changes_and_savepoint(tmp_path):
    with _open(tmp_path / "checker.npz", log=False) as db:
        tx = db.transaction()
        first = tx.key_checker()
        assert not first("a")
        tx.put("a", [1.0, 0.0, 0.0, 0.0])
        assert first("a")
        assert tx.key_checker() is first
        tx.delete("a")
        assert not first("a")
        tx.put("b", [0.0, 1.0, 0.0, 0.0])
        tx.savepoint("s")
        cached = tx.key_checker()
        tx.put("c", [0.0, 0.0, 1.0, 0.0])
        tx.rollback_to_savepoint("s")
        assert cached is not tx.key_checker()
        after = tx.key_checker()
        assert after("b")
        assert not after("c")
        result = tx.commit()
        assert result.written == 1
        assert sorted(db.keys()) == ["b"]


def test_compact_transaction_still_commits_via_fallback(tmp_path):
    with _open(tmp_path / "compact.npz", compact=True, log=False) as db:
        tx = db.transaction()
        tx.put("a", [1.0, 0.0, 0.0, 0.0], {"v": 1})
        tx.put("b", [0.0, 1.0, 0.0, 0.0], {"v": 2})
        result = tx.commit()
        assert result.written == 2
        assert sorted(db.keys()) == ["a", "b"]
        assert db.get("a")[1] == {"v": 1}


def test_staged_commit_falls_back_without_store_fast_writer(tmp_path, monkeypatch):
    with _open(tmp_path / "fallback.npz", log=False) as db:
        monkeypatch.setattr(db.store, "_write_staged_puts", None)
        tx = db.transaction()
        tx.put("a", [1.0, 0.0, 0.0, 0.0], {"v": 1})
        tx.put("b", [0.0, 1.0, 0.0, 0.0], {"v": 2})
        result = tx.commit()
        assert result.written == 2
        assert sorted(db.keys()) == ["a", "b"]
        assert db.get("b")[1] == {"v": 2}
