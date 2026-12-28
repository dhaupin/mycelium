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
    "UPDATE items SET price = price + 1.0 WHERE id = 2",
    "UPDATE items SET price = 2.0 * price WHERE id = 2",
    "UPDATE items SET price = -price WHERE id = 2",
    "UPDATE items SET price = price + 1.0, name = 'x' WHERE id = 2",
    "UPDATE items SET price = round(price + 1.0, 2) WHERE id = 2",
    "UPDATE items SET price = CASE WHEN id = 2 THEN 7.0 ELSE 0.0 END WHERE id = 2",
]


def _run_statement(path, sql, fast, params=None):
    session = connect(path)
    try:
        schema(session)
        if not fast:
            session.engine._point_update_plan = lambda *args, **options: None
            session.engine._point_key_row = lambda *args, **options: None
        try:
            result = (
                session.execute(sql, params=params)
                if params is not None
                else session.execute(sql)
            )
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


PARAMETERIZED = [
    ("UPDATE items SET price = price + ? WHERE id = ?", [1.5, 2]),
    ("UPDATE items SET price = ? WHERE id = ?", [12.0, 2]),
    ("UPDATE items SET name = ? WHERE id = ?", ["two", 2]),
    ("UPDATE items SET price = 2.0 * price WHERE id = ?", [3]),
    ("UPDATE items SET price = -price WHERE id = ?", [2]),
    ("UPDATE items SET price = price + ? WHERE id = ?", [None, 2]),
    ("UPDATE items SET price = price + ? WHERE id = ?", [1.5, "2"]),
    ("UPDATE items SET price = ? WHERE id = ?", ["bad", 2]),
    ("UPDATE items SET price = price + ? WHERE 2 = id", [1.5, 2]),
    ("UPDATE items SET price = price + ? WHERE id = 99", [1.5, 99]),
]


@pytest.mark.parametrize("sql,params", PARAMETERIZED)
def test_compiled_update_agrees_with_the_general_path(tmp_path, sql, params):
    fast = _run_statement(tmp_path / "fast.npz", sql, True, params)
    general = _run_statement(tmp_path / "general.npz", sql, False, params)
    assert fast == general


def _settings_schema(session):
    session.execute(
        "CREATE TABLE settings ("
        "id INTEGER PRIMARY KEY, label TEXT NOT NULL DEFAULT 'new', "
        "note TEXT, count INTEGER NOT NULL DEFAULT 0)"
    )
    session.execute(
        "INSERT INTO settings (id, label, note, count) VALUES "
        "(1, 'old', NULL, 3), (2, 'keep', 'x', 4), (3, 'dry', NULL, 0)"
    )


def _settings_rows(session):
    return list(
        session.query("SELECT id, label, note, count FROM settings ORDER BY id").rows
    )


SETTINGS_STATEMENTS = [
    "UPDATE settings SET label = DEFAULT WHERE id = 1",
    "UPDATE settings SET note = 'set', count = count + 2 WHERE id = 1",
    "UPDATE settings SET label = NULL WHERE id = 2",
    "UPDATE settings SET note = NULL, count = DEFAULT WHERE id = 2",
    "UPDATE settings SET label = label + '!' WHERE id = 3",
]


@pytest.mark.parametrize("sql", SETTINGS_STATEMENTS)
def test_compiled_update_agrees_for_defaults_and_not_null(tmp_path, sql):
    def run(path, fast):
        session = connect(path)
        try:
            _settings_schema(session)
            if not fast:
                session.engine._point_update_plan = lambda *args, **options: None
                session.engine._point_key_row = lambda *args, **options: None
            try:
                result = session.execute(sql)
                outcome = (result.tag, result.rows)
            except SQLError as error:
                outcome = ("error", error.code, str(error))
            return outcome, _settings_rows(session)
        finally:
            session.close()

    assert run(tmp_path / "fast.npz", True) == run(tmp_path / "general.npz", False)


def test_compiled_update_reads_staged_transaction_rows(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        session.execute("BEGIN")
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.5, 2]
        ).tag == "UPDATE 1"
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.5, 2]
        ).tag == "UPDATE 1"
        assert list(
            session.query("SELECT price FROM items WHERE id = 2").rows
        ) == [(23.0,)]
        session.execute("ROLLBACK")
        assert prices(session) == [(1, 10.0), (2, 20.0), (3, 30.0)]
        session.execute("BEGIN")
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.5, 2]
        ).tag == "UPDATE 1"
        session.execute("COMMIT")
        assert prices(session) == [(1, 10.0), (2, 21.5), (3, 30.0)]
    finally:
        session.close()


def test_compiled_update_skips_the_generic_row_builder(tmp_path, monkeypatch):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        monkeypatch.setattr(
            session.engine,
            "_point_key_row",
            lambda *args, **options: (_ for _ in ()).throw(
                AssertionError("generic point row must not run")
            ),
        )
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.5, 2]
        ).tag == "UPDATE 1"
        assert len(session.engine._point_update_memo) == 1
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.5, 3]
        ).tag == "UPDATE 1"
        assert len(session.engine._point_update_memo) == 1
        assert prices(session) == [(1, 10.0), (2, 21.5), (3, 31.5)]
    finally:
        session.close()


def test_compiled_update_bigint_key_and_prefixed_table(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        session.execute(
            "CREATE TABLE first (id BIGINT PRIMARY KEY, label TEXT NOT NULL)"
        )
        session.execute(
            "CREATE TABLE second (id BIGINT PRIMARY KEY, label TEXT NOT NULL)"
        )
        session.execute("INSERT INTO first (id, label) VALUES (7, 'a')")
        session.execute("INSERT INTO second (id, label) VALUES (7, 'a'), (8, 'b')")
        assert session.execute(
            "UPDATE second SET label = ? WHERE id = ?", params=["B", 8]
        ).tag == "UPDATE 1"
        assert list(session.query("SELECT id, label FROM first ORDER BY id").rows) == [
            (7, "a"),
        ]
        assert list(session.query("SELECT id, label FROM second ORDER BY id").rows) == [
            (7, "a"),
            (8, "B"),
        ]
    finally:
        session.close()


def test_compiled_update_does_not_materialize_omitted_columns(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        session.execute(
            "CREATE TABLE sparse (id INTEGER PRIMARY KEY, n INTEGER, s TEXT)"
        )
        session.execute("INSERT INTO sparse (id, n) VALUES (1, 5)")
        assert session.execute(
            "UPDATE sparse SET n = n + ? WHERE id = ?", params=[1, 1]
        ).tag == "UPDATE 1"
        table = session.engine._table("sparse")
        payload = session.engine.db.store.payload_for_key(table.prefix + "1")
        assert payload == {"n": 6}
    finally:
        session.close()


def test_compiled_update_plan_invalidates_on_schema_change(tmp_path):
    session = connect(tmp_path / "point.npz")
    try:
        schema(session)
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.0, 2]
        ).tag == "UPDATE 1"
        assert len(session.engine._point_update_memo) == 1
        session.execute("ALTER TABLE items ADD COLUMN extra INTEGER")
        assert session.execute(
            "UPDATE items SET price = price + ? WHERE id = ?", params=[1.0, 2]
        ).tag == "UPDATE 1"
        assert len(session.engine._point_update_memo) == 1
        assert list(
            session.query("SELECT price, extra FROM items WHERE id = 2").rows
        ) == [(22.0, None)]
    finally:
        session.close()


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
