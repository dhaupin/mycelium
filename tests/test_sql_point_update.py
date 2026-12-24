"""T394: a point UPDATE resolves its row from the storage key."""

from __future__ import annotations

import pytest

from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors import get_connector


def connect(path, **options):
    return get_connector("embedded").connect(path, dim=4, **options)


def schema(session):
    session.execute(
        "CREATE TABLE items ("
        "id INTEGER PRIMARY KEY, price REAL NOT NULL, name TEXT NOT NULL)"
    )
    session.execute(
        "INSERT INTO items (id, price, name) VALUES "
        "(1, 10.0, 'one'), (2, 20.0, 'two'), (3, 30.0, 'three')"
    )


def prices(session):
    return list(session.query("SELECT id, price FROM items ORDER BY id").rows)


def test_integer_literal_update_takes_the_key_path(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = 11.5 WHERE id = 2"
        ).tag == "UPDATE 1"
        assert prices(session) == [(1, 10.0), (2, 11.5), (3, 30.0)]
    finally:
        session.close()


def test_flipped_key_reference_matches(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = 1.0 WHERE 1 = id"
        ).tag == "UPDATE 1"
        assert prices(session) == [(1, 1.0), (2, 20.0), (3, 30.0)]
    finally:
        session.close()


def test_missing_key_updates_nothing(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = 99.0 WHERE id = 42"
        ).tag == "UPDATE 0"
        assert prices(session) == [(1, 10.0), (2, 20.0), (3, 30.0)]
    finally:
        session.close()


def test_text_key_matches_its_declared_type(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        session.execute(
            "CREATE TABLE docs (id TEXT PRIMARY KEY, title TEXT NOT NULL)"
        )
        session.execute(
            "INSERT INTO docs (id, title) VALUES ('a', 'alpha'), ('b', 'beta')"
        )
        assert session.execute(
            "UPDATE docs SET title = 'ALPHA' WHERE id = 'a'"
        ).tag == "UPDATE 1"
        assert list(session.query("SELECT id, title FROM docs ORDER BY id").rows) == [
            ("a", "ALPHA"),
            ("b", "beta"),
        ]
    finally:
        session.close()


STATEMENTS = [
    "UPDATE items SET price = 11.0 WHERE id = 2",
    "UPDATE items SET price = 11.0 WHERE 2 = id",
    "UPDATE items SET price = 11.0 WHERE items.id = 2",
    "UPDATE items SET price = 11.0, name = 'x' WHERE id = 2",
    "UPDATE items SET price = 11.0 WHERE id = '2'",
    "UPDATE items SET price = 11.0 WHERE id = 2.0",
    "UPDATE items SET price = 11.0 WHERE id = NULL",
    "UPDATE items SET price = 11.0 WHERE id >= 2",
    "UPDATE items SET price = 11.0 WHERE id = 2 AND price > 0",
    "UPDATE items SET price = 11.0 WHERE id = 2 OR id = 3",
    "UPDATE items SET price = 11.0 WHERE id = 99",
    "UPDATE items SET price = 11.0 WHERE name = 'two'",
    "UPDATE items SET name = 'x' WHERE id = 1 RETURNING id, name",
]


def _run_statement(path, sql, fast):
    session = connect(path)
    try:
        schema(session)
        if not fast:
            session.engine._point_key_row = lambda *args, **options: None
        try:
            result = session.execute(sql)
            outcome = (result.tag, result.rows)
        except SQLError as error:
            outcome = ("error", error.code)
        rows = list(
            session.query("SELECT id, price, name FROM items ORDER BY id").rows
        )
    finally:
        session.close()
    return outcome, rows


@pytest.mark.parametrize("sql", STATEMENTS)
def test_key_path_agrees_with_the_general_path(tmp_path, sql):
    """Every predicate shape must answer the same with and without the fast path."""
    fast = _run_statement(tmp_path / "fast.npz", sql, True)
    general = _run_statement(tmp_path / "general.npz", sql, False)
    assert fast == general


def test_wider_predicates_keep_the_general_path(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = 0.5 WHERE id >= 2"
        ).tag == "UPDATE 2"
        assert session.execute(
            "UPDATE items SET price = 7.0 WHERE id = 1 AND price > 0"
        ).tag == "UPDATE 1"
        assert session.execute(
            "UPDATE items SET price = 8.0 WHERE id = 3 OR id = 9"
        ).tag == "UPDATE 1"
        assert prices(session) == [(1, 7.0), (2, 0.5), (3, 8.0)]
    finally:
        session.close()


def test_null_and_float_key_values_never_match(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = 5.0 WHERE id = NULL"
        ).tag == "UPDATE 0"
        assert session.execute(
            "UPDATE items SET price = 5.0 WHERE id = 1.0"
        ).tag == "UPDATE 1"
        assert prices(session) == [(1, 5.0), (2, 20.0), (3, 30.0)]
    finally:
        session.close()


def test_bound_key_parameter_takes_the_key_path(tmp_path):
    engine_path = tmp_path / "engine.npz"
    session = connect(engine_path)
    try:
        schema(session)
    finally:
        session.close()
    from mycelium import MyceliumDB
    from mycelium_ext.adapters.sql.catalog import Catalog

    db = MyceliumDB.open(engine_path)
    try:
        engine = Engine(db, Catalog.from_store(db, table="items", key="id"))
        assert engine.execute(
            "UPDATE items SET price = 44.0 WHERE id = $1", (3,)
        ).tag == "UPDATE 1"
        assert engine.execute(
            "UPDATE items SET price = 45.0 WHERE id = $1", ("3",)
        ).tag == "UPDATE 1"
        assert engine.execute("SELECT id, price FROM items ORDER BY id").rows == (
            (1, 10.0),
            (2, 20.0),
            (3, 45.0),
        )
    finally:
        db.close()


def test_returning_uses_the_new_row(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        result = session.execute(
            "UPDATE items SET price = price + 5.0 WHERE id = 2 RETURNING id, price"
        )
        assert result.tag == "UPDATE 1"
        assert result.rows == ((2, 25.0),)
    finally:
        session.close()


def test_prefixed_table_resolves_its_storage_key(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        session.execute(
            "CREATE TABLE first (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
        )
        session.execute(
            "CREATE TABLE second (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
        )
        session.execute("INSERT INTO first (id, name) VALUES (1, 'a'), (2, 'b')")
        session.execute("INSERT INTO second (id, name) VALUES (1, 'a'), (2, 'b')")
        assert session.execute(
            "UPDATE second SET name = 'B' WHERE id = 2"
        ).tag == "UPDATE 1"
        assert list(session.query("SELECT id, name FROM first ORDER BY id").rows) == [
            (1, "a"),
            (2, "b"),
        ]
        assert list(session.query("SELECT id, name FROM second ORDER BY id").rows) == [
            (1, "a"),
            (2, "B"),
        ]
    finally:
        session.close()


def test_composite_key_stays_on_the_general_path(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        session.execute(
            "CREATE TABLE pairs (a INTEGER NOT NULL, b TEXT NOT NULL, "
            "value REAL NOT NULL, PRIMARY KEY (a, b))"
        )
        session.execute(
            "INSERT INTO pairs (a, b, value) VALUES (1, 'x', 1.0), (1, 'y', 2.0)"
        )
        assert session.execute(
            "UPDATE pairs SET value = 9.0 WHERE a = 1 AND b = 'y'"
        ).tag == "UPDATE 1"
        assert list(session.query("SELECT a, b, value FROM pairs ORDER BY b").rows) == [
            (1, "x", 1.0),
            (1, "y", 9.0),
        ]
    finally:
        session.close()


@pytest.mark.parametrize("sql", ["id = 2", "2 = id"])
def test_key_update_assignments_still_apply(tmp_path, sql):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            f"UPDATE items SET id = 9 WHERE {sql}"
        ).tag == "UPDATE 1"
        assert list(session.query("SELECT id, price FROM items ORDER BY id").rows) == [
            (1, 10.0),
            (3, 30.0),
            (9, 20.0),
        ]
    finally:
        session.close()
