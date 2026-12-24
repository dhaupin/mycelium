"""Point deletes defer row compaction without changing row order."""

from __future__ import annotations

import numpy as np

from mycelium import MyceliumDB
from mycelium.store import MyceliumKV
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _engine(db, dialect="sqlite"):
    return Engine(db, Catalog.from_store(db), dialect=dialect)


def test_sql_unordered_limit_keeps_insertion_order_after_point_delete(tmp_path):
    path = tmp_path / "order.npz"
    with MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    ) as db:
        sql = _engine(db)
        sql.execute("CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT)")
        for index in range(1, 9):
            sql.execute(
                f"INSERT INTO items VALUES ('{index}', 'n{index}')"
            )
        assert sql.execute("SELECT id FROM items LIMIT 20").rows == tuple(
            (str(index),) for index in range(1, 9)
        )
        assert sql.execute("DELETE FROM items WHERE id = '4'").tag == "DELETE 1"
        assert sql.execute("SELECT id FROM items LIMIT 20").rows == (
            ("1",),
            ("2",),
            ("3",),
            ("5",),
            ("6",),
            ("7",),
            ("8",),
        )
    with MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    ) as db:
        sql = _engine(db)
        assert sql.execute("SELECT id FROM items LIMIT 20").rows == (
            ("1",),
            ("2",),
            ("3",),
            ("5",),
            ("6",),
            ("7",),
            ("8",),
        )


def test_deferred_delete_reput_appends_and_snapshot_compacts(tmp_path):
    path = tmp_path / "store.npz"
    store = MyceliumKV(4, path=path, index="flat", auto_flush=False, fsync=False)
    store.put_many(
        ["a", "b", "c"],
        [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2]],
        [{"n": 0}, {"n": 1}, {"n": 2}],
    )
    store.delete("b")
    assert store._tombstones
    assert len(store) == 2
    assert store.keys() == ["a", "c"]
    assert "b" not in store
    assert store.ordered_keys() == ["a", "c"]
    assert store.key_bounds() == ("a", "c")
    assert [key for key, _ in store.iter_payloads()] == ["a", "c"]
    assert [key for key, _ in store._iter_payload_refs()] == ["a", "c"]

    store.put("b", [3, 3, 3, 3], {"n": 3})
    assert store.keys() == ["a", "c", "b"]
    assert store.get("b")[1] == {"n": 3}
    assert np.allclose(store.get("c")[0], [2, 2, 2, 2])
    assert [match.key for match in store.nearest([2, 2, 2, 2], k=3)] == [
        "c",
        "b",
        "a",
    ]

    store.flush()
    assert not store._tombstones
    loaded = MyceliumKV.load(path, fsync=False)
    assert loaded.keys() == ["a", "c", "b"]
    assert len(loaded) == 3
    assert loaded.get("b")[1] == {"n": 3}


def test_payload_index_and_grouped_columns_follow_deferred_delete(tmp_path):
    path = tmp_path / "payload.npz"
    with MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    ) as db:
        sql = _engine(db)
        sql.execute("CREATE TABLE items (id TEXT PRIMARY KEY, g INTEGER, v BLOB)")
        for index in range(6):
            sql.execute(
                f"INSERT INTO items VALUES ('k{index}', {index % 2}, '[1,0]')"
            )
        db.build_payload_index()
        assert sql.execute("DELETE FROM items WHERE id = 'k2'").tag == "DELETE 1"
        assert list(db.keys()) == [
            "items\x1fk0",
            "items\x1fk1",
            "items\x1fk3",
            "items\x1fk4",
            "items\x1fk5",
        ]
        assert db.count({"g": 0}) == 2
        assert db.payload_index_stats()["keys"] == 5
        assert sql.execute(
            "SELECT g, count(*) FROM items GROUP BY g ORDER BY g"
        ).rows == ((0, 2), (1, 3))
        hits = db.search(np.array([1.0, 0.0]), k=5, where={"g": 1})
        assert {hit.key for hit in hits} <= {"items\x1fk1", "items\x1fk3", "items\x1fk5"}


def test_wal_replay_and_verify_after_point_delete(tmp_path):
    path = tmp_path / "wal.npz"
    store = MyceliumKV(
        4, path=path, index="flat", auto_flush=False, log=True, fsync=False
    )
    store.put_many(
        ["a", "b", "c", "d"],
        np.eye(4, dtype=float)[:4],
        [{"n": index} for index in range(4)],
    )
    store.flush()
    store.delete("b")
    loaded = MyceliumKV.load(path, fsync=False)
    assert loaded.keys() == ["a", "c", "d"]
    assert not loaded._tombstones

    with MyceliumDB.open(
        path, dim=4, index="flat", compact=False, auto_flush=False, log=True, fsync=False
    ) as db:
        db.put("x", [9, 9, 9, 9], {"n": 9})
        db.delete("a")
        assert db.verify()["ok"] is True
        db.flush()
        assert db.verify()["ok"] is True
        assert len(db) == 3


def test_compact_store_keeps_codes_aligned_after_deferred_delete(tmp_path):
    path = tmp_path / "compact.npz"
    store = MyceliumKV(
        4,
        path=path,
        index="flat",
        compact=True,
        auto_flush=False,
        fsync=False,
    )
    for index in range(6):
        store.put(f"k{index}", np.full(4, float(index)))
    store.delete("k2")
    store.flush()
    loaded = MyceliumKV.load(path, fsync=False)
    assert loaded.keys() == ["k0", "k1", "k3", "k4", "k5"]
    assert len(loaded._codes) == 5
    assert all(code is not None for code in loaded._codes)


def test_direct_portable_export_compacts_deferred_deletes(tmp_path):
    from mycelium.portable import export_store
    from mycelium.portable_reader import load_portable

    path = tmp_path / "compact.npz"
    output = tmp_path / "out.mycs"
    store = MyceliumKV(
        4, path=path, index="flat", compact=True, auto_flush=False, fsync=False
    )
    for index in range(4):
        store.put(f"k{index}", np.full(4, float(index)))
    store.flush()
    store.delete("k2")
    info = export_store(store, output, created="2026-01-01T00:00:00Z")
    snapshot = load_portable(output)
    assert info["count"] == 3
    assert snapshot.count == 3
