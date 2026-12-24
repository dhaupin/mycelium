"""The pre-planned single-row INSERT agrees with the general row loop."""

from __future__ import annotations

import numpy as np
import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError

SCHEMA = (
    "CREATE TABLE items (id INTEGER PRIMARY KEY, category TEXT NOT NULL, "
    "price REAL NOT NULL, qty INTEGER NOT NULL, name TEXT NOT NULL)"
)
INSERT_SQL = "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?)"
ROWS = [
    (1, "cat-01", 1.5, 3, "item-1"),
    (2, "cat-02", 2.25, 4, "item-2"),
    (3, "cat-03", 3.75, 5, "item-3"),
    (4, "cat-01", 0.0, 0, "item-4"),
]


def _engine(tmp_path, name: str, *, general: bool = False):
    db = MyceliumDB.open(
        tmp_path / name, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    if general:
        engine._insert_fast_plan = lambda *args, **kwargs: None
    engine.execute(SCHEMA)
    return db, engine


def _state(db):
    keys = sorted(db.keys())
    return [db.get(key)[1] for key in keys]


@pytest.mark.parametrize("general", [False, True])
def test_full_width_insert_stores_the_same_rows(tmp_path, general):
    db, engine = _engine(tmp_path, f"rows-{general}.myc", general=general)
    for row in ROWS:
        engine.execute(INSERT_SQL, row)
    assert _state(db) == [
        {"category": "cat-01", "price": 1.5, "qty": 3, "name": "item-1"},
        {"category": "cat-02", "price": 2.25, "qty": 4, "name": "item-2"},
        {"category": "cat-03", "price": 3.75, "qty": 5, "name": "item-3"},
        {"category": "cat-01", "price": 0.0, "qty": 0, "name": "item-4"},
    ]
    assert [key.split("\x1f")[-1] for key in sorted(db.keys())] == ["1", "2", "3", "4"]
    assert tuple(engine.execute("SELECT count(*) FROM items").rows[0]) == (4,)
    db.close()


def test_fast_path_is_the_one_that_runs(tmp_path):
    _, engine = _engine(tmp_path, "used.myc")
    statement = engine._parse_cached(INSERT_SQL)
    table = engine._write_table(statement.table)
    assert engine._insert_plan(table, statement)[6] is not None


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, 'fixed')",
        "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT (id) DO NOTHING",
        "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?) "
        "RETURNING id",
        "INSERT INTO items (id, category, name) VALUES (?, ?, ?)",
        "INSERT INTO items (id, category, price, qty, name) VALUES (?, ?, ?, ?, ?), "
        "(?, ?, 1.0, 1, 'fixed')",
    ],
)
def test_other_shapes_keep_the_general_path(tmp_path, sql):
    _, engine = _engine(tmp_path, "general.myc")
    statement = engine._parse_cached(sql)
    table = engine._write_table(statement.table)
    assert engine._insert_plan(table, statement)[6] is None


def test_a_batch_statement_uses_the_fast_path(tmp_path):
    """A repeated shape is the same layout, so a batch shares the descriptor."""
    _, engine = _engine(tmp_path, "batch.myc")
    statement = engine._parse_cached(
        "INSERT INTO items (id, category, price, qty, name) VALUES "
        "(?, ?, ?, ?, ?), (?, ?, ?, ?, ?)"
    )
    table = engine._write_table(statement.table)
    fast = engine._insert_plan(table, statement)[6]
    assert fast is not None
    assert fast[-2] == 2  # row_count; key_bigint follows it


def test_duplicate_key_still_fails(tmp_path):
    _, engine = _engine(tmp_path, "dup.myc")
    engine.execute(INSERT_SQL, ROWS[0])
    with pytest.raises(SQLError) as caught:
        engine.execute(INSERT_SQL, (1, "cat-09", 9.0, 9, "other"))
    assert caught.value.code == "23505"


def test_not_null_still_fails(tmp_path):
    _, engine = _engine(tmp_path, "null.myc")
    with pytest.raises(SQLError) as caught:
        engine.execute(INSERT_SQL, (1, None, 1.0, 1, "item"))
    assert caught.value.code == "23502"


def test_reserved_separator_still_fails(tmp_path):
    """The implicit ``documents`` table has no prefix, so the rule applies."""
    db = MyceliumDB.open(
        tmp_path / "sep.myc", dim=4, compact=False, auto_flush=False, log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, title TEXT)")
    with pytest.raises(SQLError) as caught:
        engine.execute(
            "INSERT INTO documents (id, title) VALUES (?, ?)", ("a\x1fb", "item")
        )
    assert caught.value.code == "22023"
    db.close()


def test_missing_autoincrement_key_generates_one(tmp_path):
    _, engine = _engine(tmp_path, "auto.myc")
    engine.execute(INSERT_SQL, ROWS[0])
    result = engine.execute(
        "INSERT INTO items (category, price, qty, name) VALUES (?, ?, ?, ?)",
        ("cat-07", 7.0, 7, "generated"),
    )
    assert result.tag == "INSERT 0 1"
    rows = engine.execute("SELECT id, name FROM items ORDER BY id").rows
    assert [tuple(row) for row in rows] == [(1, "item-1"), (2, "generated")]


def test_vector_table_row_matches_the_general_path(tmp_path):
    for general in (False, True):
        db = MyceliumDB.open(
            tmp_path / f"vec-{general}.myc", dim=4, compact=False,
            auto_flush=False, log=False, fsync=False,
        )
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        if general:
            engine._insert_fast_plan = lambda *args, **kwargs: None
        engine.execute(
            "CREATE TABLE docs (id TEXT PRIMARY KEY, title TEXT NOT NULL, "
            "embedding VECTOR(4))"
        )
        engine.execute(
            "INSERT INTO docs (id, title, embedding) VALUES (?, ?, ?)",
            ("a", "first", [1.0, 2.0, 3.0, 4.0]),
        )
        stored = [key for key in db.keys() if key.endswith("a")]
        vector, payload = db.get(stored[0])
        assert np.allclose(vector, [1.0, 2.0, 3.0, 4.0])
        assert payload == {"title": "first"}
        db.close()


def test_vectorless_batch_rows_do_not_share_one_vector(tmp_path):
    """A plan's zero vector is one object; staged rows must not alias it."""
    db = MyceliumDB.open(
        tmp_path / "alias.myc", dim=4, compact=False,
        auto_flush=False, log=False, fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    engine.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    engine.execute("BEGIN")
    engine.execute(
        "INSERT INTO t (id, name) VALUES (?, ?), (?, ?), (?, ?)",
        (1, "a", 2, "b", 3, "c"),
    )
    engine.execute("COMMIT")

    vectors = list(db.store._vectors)
    assert len({id(vector) for vector in vectors}) == 3
    assert len({vector.__array_interface__["data"][0] for vector in vectors}) == 3

    vectors[0][0] = 9.0
    assert np.allclose(vectors[1], 0.0)
    assert np.allclose(vectors[2], 0.0)
    db.close()
