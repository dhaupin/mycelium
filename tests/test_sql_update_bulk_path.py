"""Focused coverage for the bulk UPDATE and put_many fast path."""

from __future__ import annotations

import numpy as np

from mycelium import MyceliumDB
from mycelium.store.kv import MyceliumKV
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(path, *, dim=4, log=True):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=log,
        fsync=False,
    )


def _engine(db, root):
    catalog = Catalog.from_store(
        db,
        table="records",
        key="id",
        vector=None,
        schema_path=root / "schema.json",
    )
    return Engine(db, catalog, dialect="sqlite")


def test_vectorless_bulk_update_wal_replay_and_payload_index(tmp_path):
    path = tmp_path / "bulk.npz"
    db = _open(path)
    try:
        engine = _engine(db, tmp_path)
        engine.execute(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER NOT NULL, s TEXT)"
        )
        for number in range(80):
            engine.execute(
                "INSERT INTO notes VALUES (?, ?, ?)",
                [f"k{number:03d}", number, f"s{number % 7}"],
            )
        db.build_payload_index()
        db.flush()

        engine.execute("UPDATE notes SET n = n + 1")
        assert db.verify()["payload_index_ok"] is True
        assert engine.execute(
            "SELECT id, n FROM notes WHERE n = 41 ORDER BY id"
        ).rows == (("k040", 41),)

        # The snapshot is stale here; a second reader must replay the WAL frame.
        loaded = MyceliumKV.load(
            path, repair_wal=False, auto_flush=False, fsync=False
        )
        by_suffix = {key.rsplit("\x1f", 1)[-1]: key for key in loaded.keys()}
        assert loaded._payload_ref(by_suffix["k040"])["n"] == 41
        assert loaded._payload_ref(by_suffix["k000"])["n"] == 1
        assert loaded._payload_ref(by_suffix["k079"])["n"] == 80
    finally:
        db.close()


def test_bulk_update_keeps_row_images_for_returning_and_triggers(tmp_path):
    path = tmp_path / "images.npz"
    db = _open(path, log=False)
    try:
        engine = _engine(db, tmp_path)
        engine.execute(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER NOT NULL)"
        )
        engine.execute("CREATE TABLE changes (id INTEGER PRIMARY KEY, note_id TEXT, n INTEGER)")
        engine.execute(
            "CREATE TRIGGER notes_after_update AFTER UPDATE ON notes "
            "BEGIN INSERT INTO changes (note_id, n) VALUES (NEW.id, NEW.n); END"
        )
        for number in range(5):
            engine.execute(
                "INSERT INTO notes VALUES (?, ?)", [f"k{number}", number]
            )

        result = engine.execute(
            "UPDATE notes SET n = n + 10 WHERE n < 2 RETURNING id, n"
        )
        assert result.rows == (("k0", 10), ("k1", 11))
        assert engine.execute(
            "SELECT note_id, n FROM changes ORDER BY note_id"
        ).rows == (("k0", 10), ("k1", 11))
        assert engine.execute(
            "SELECT id, n FROM notes ORDER BY id"
        ).rows == (
            ("k0", 10),
            ("k1", 11),
            ("k2", 2),
            ("k3", 3),
            ("k4", 4),
        )
    finally:
        db.close()


def test_bulk_update_composite_key_change_still_moves_rows(tmp_path):
    path = tmp_path / "composite.npz"
    db = _open(path, log=False)
    try:
        engine = _engine(db, tmp_path)
        engine.execute(
            "CREATE TABLE t (a TEXT, b INTEGER, v TEXT, PRIMARY KEY(a, b))"
        )
        for letter in "abc":
            for number in range(3):
                engine.execute(
                    "INSERT INTO t VALUES (?, ?, ?)",
                    [letter, number, f"{letter}{number}"],
                )
        engine.execute("UPDATE t SET b = b + 10 WHERE a = 'c'")
        assert engine.execute(
            "SELECT a, b, v FROM t ORDER BY a, b"
        ).rows == (
            ("a", 0, "a0"),
            ("a", 1, "a1"),
            ("a", 2, "a2"),
            ("b", 0, "b0"),
            ("b", 1, "b1"),
            ("b", 2, "b2"),
            ("c", 10, "c0"),
            ("c", 11, "c1"),
            ("c", 12, "c2"),
        )
    finally:
        db.close()


def test_put_many_changed_handles_replaced_new_and_duplicate_keys(tmp_path):
    db = _open(tmp_path / "mix.npz", dim=2, log=True)
    try:
        db.put_many(
            ["a", "b"],
            np.zeros((2, 2), dtype=np.float32),
            [{"n": 1, "s": "x"}, {"n": 2, "s": "y"}],
        )
        db.build_payload_index()

        db.put_many(
            ["a", "c", "a"],
            np.ones((3, 2), dtype=np.float32),
            [
                {"n": 10, "s": "x"},
                {"n": 3, "s": "z"},
                {"n": 11, "s": "x"},
            ],
            changed=("n",),
        )
        assert db.verify()["payload_index_ok"] is True
        index = db.store._payload_index
        assert index.lookup("n", 1) == set()
        assert index.lookup("n", 2) == {"b"}
        assert index.lookup("n", 3) == {"c"}
        assert index.lookup("n", 10) == set()
        assert index.lookup("n", 11) == {"a"}
        assert db.get("a")[1] == {"n": 11, "s": "x"}
    finally:
        db.close()
