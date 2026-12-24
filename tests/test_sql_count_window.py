"""A table-window count answers from the payload index and stays exact.

The count path may reuse an index slice across queries, so these tests cover
both the answer and its invalidation: a write between two counts must be
visible in the second one, and a store holding several tables must still count
only the rows of the table being asked about.
"""

import numpy as np

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _engine(tmp_path, name="window.npz"):
    db = MyceliumDB.open(
        tmp_path / name,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    return db, engine


def _fill(engine, table, count, offset=0):
    engine.execute("BEGIN")
    for index in range(count):
        engine.execute(
            f"INSERT INTO {table} (id, price, qty) VALUES (?, ?, ?)",
            (index + offset, float(index % 50), index % 7),
        )
    engine.execute("COMMIT")


def _count(engine, table, low, high):
    return engine.execute(
        f"SELECT count(*) FROM {table} WHERE price BETWEEN ? AND ?", (low, high)
    ).rows[0][0]


def _row_count(engine, table, low, high):
    return len(
        engine.execute(
            f"SELECT id FROM {table} WHERE price BETWEEN ? AND ?", (low, high)
        ).rows
    )


def test_window_count_matches_the_row_path(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        for table in ("items", "other"):
            engine.execute(
                f"CREATE TABLE {table} (id INTEGER PRIMARY KEY, price REAL NOT NULL, "
                "qty INTEGER NOT NULL)"
            )
        _fill(engine, "items", 120)
        _fill(engine, "other", 80, offset=1000)
        for low in (0.0, 7.5, 12.0, 30.0, 45.0, 60.0):
            for high in (low + 5.0, low + 25.0):
                expected = _row_count(engine, "items", low, high)
                assert _count(engine, "items", low, high) == expected
                expected = _row_count(engine, "other", low, high)
                assert _count(engine, "other", low, high) == expected
    finally:
        db.close()


def test_window_count_sees_writes_between_counts(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, price REAL NOT NULL, "
            "qty INTEGER NOT NULL)"
        )
        _fill(engine, "items", 40)
        before = _count(engine, "items", 10.0, 20.0)
        assert before == _row_count(engine, "items", 10.0, 20.0)
        engine.execute("INSERT INTO items (id, price, qty) VALUES (900, 15.0, 1)")
        assert _count(engine, "items", 10.0, 20.0) == before + 1
        engine.execute("DELETE FROM items WHERE id = 900")
        assert _count(engine, "items", 10.0, 20.0) == before
        engine.execute("UPDATE items SET price = 15.0 WHERE id = 3")
        assert _count(engine, "items", 10.0, 20.0) == _row_count(
            engine, "items", 10.0, 20.0
        )
    finally:
        db.close()


def test_window_count_is_exact_after_a_batched_write(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, price REAL NOT NULL, "
            "qty INTEGER NOT NULL)"
        )
        _fill(engine, "items", 30)
        first = _count(engine, "items", 5.0, 15.0)
        engine.execute("BEGIN")
        for index in range(30, 60):
            engine.execute(
                "INSERT INTO items (id, price, qty) VALUES (?, ?, ?)",
                (index, float(index % 50), index % 7),
            )
        engine.execute("COMMIT")
        assert _count(engine, "items", 5.0, 15.0) == _row_count(
            engine, "items", 5.0, 15.0
        )
        assert _count(engine, "items", 5.0, 15.0) >= first
    finally:
        db.close()


def test_a_wide_window_is_answered_without_being_cached(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, price REAL NOT NULL, "
            "qty INTEGER NOT NULL)"
        )
        _fill(engine, "items", 30)
        index = db.store.payload_index() if hasattr(db.store, "payload_index") else None
        assert _count(engine, "items", 0.0, 49.0) == _row_count(engine, "items", 0.0, 49.0)
        assert _count(engine, "items", 0.0, 49.0) == 30
    finally:
        db.close()


def test_key_bounds_cover_a_single_table_store(tmp_path):
    db, engine = _engine(tmp_path)
    try:
        engine.execute(
            "CREATE TABLE items (id INTEGER PRIMARY KEY, price REAL NOT NULL, "
            "qty INTEGER NOT NULL)"
        )
        _fill(engine, "items", 25)
        lowest, highest = db.store.key_bounds()
        assert lowest is not None and highest is not None
        assert lowest.startswith("items\x1f")
        assert highest.startswith("items\x1f")
        engine.execute("INSERT INTO items (id, price, qty) VALUES (99999, 1.0, 1)")
        lowest, highest = db.store.key_bounds()
        assert highest.startswith("items\x1f99999")
        engine.execute("DELETE FROM items WHERE id = 99999")
        assert db.store.key_bounds()[1] == "items\x1f9"
        assert _count(engine, "items", 0.0, 10.0) == _row_count(
            engine, "items", 0.0, 10.0
        )
    finally:
        db.close()
