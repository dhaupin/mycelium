"""Bulk and parameterized INSERT throughput paths, with behavioral parity."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine, _ast_is_immutable
from mycelium_ext.adapters.sql.parser import (
    Literal,
    SQLSyntaxError,
    Unary,
    parse,
)


def _open(path, dim=4):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )


def _sqlite_engine(tmp_path, name="bulk.npz"):
    db = _open(tmp_path / name)
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    return db, engine


@pytest.fixture(params=("sqlite", "postgres"))
def engine(request, tmp_path):
    db = _open(tmp_path / f"{request.param}.npz")
    engine = Engine(db, Catalog.from_store(db), dialect=request.param)
    engine.execute(
        "CREATE TABLE items ("
        "id TEXT PRIMARY KEY, name TEXT NOT NULL, "
        "qty INTEGER DEFAULT 7, payload TEXT)"
    )
    try:
        yield engine
    finally:
        db.close()


def test_literal_values_defaults_and_expressions_match_parameters(engine):
    engine.execute(
        "INSERT INTO items (id, name, qty, payload) VALUES "
        "('lit1', 'O''Brien', 5, 'x'), "
        "('lit2', 'B', DEFAULT, NULL), "
        "('lit3', 'C', -2, CAST(4 AS TEXT)), "
        "('lit4', 'D', 1 + 2, 'z')"
    )
    if engine.dialect.name == "sqlite":
        markers = "?, ?, ?, ?"
    else:
        markers = "$1, $2, $3, $4"
    for key, name, qty, payload in (
        ("par1", "O'Brien", 5, "x"),
        ("par2", "B", 7, None),
        ("par3", "C", -2, "4"),
        ("par4", "D", 3, "z"),
    ):
        engine.execute(
            "INSERT INTO items (id, name, qty, payload) "
            f"VALUES ({markers})",
            [key, name, qty, payload],
        )
    literal_rows = engine.execute(
        "SELECT substr(id, 4), name, qty, payload FROM items "
        "WHERE id LIKE 'lit%' ORDER BY id"
    ).rows
    parameter_rows = engine.execute(
        "SELECT substr(id, 4), name, qty, payload FROM items "
        "WHERE id LIKE 'par%' ORDER BY id"
    ).rows
    assert literal_rows == parameter_rows
    assert literal_rows == (
        ("1", "O'Brien", 5, "x"),
        ("2", "B", 7, None),
        ("3", "C", -2, "4"),
        ("4", "D", 3, "z"),
    )


def test_bare_insert_literals_and_number_errors():
    statement = parse(
        "INSERT INTO items (id, name, qty, payload) VALUES "
        "('a', 'x', TRUE, FALSE), ('b', 'y', NULL, 2.5)"
    )
    first = statement.rows[0]
    second = statement.rows[1]
    assert first[:2] == (Literal("a"), Literal("x"))
    assert first[2] == Literal(True) and first[3] == Literal(False)
    assert second[2] == Literal(None) and second[3] == Literal(2.5)

    negative = parse(
        "INSERT INTO items (id, name, qty, payload) VALUES ('a','x',-3,'p')"
    )
    assert isinstance(negative.rows[0][2], Unary)

    with pytest.raises(SQLSyntaxError):
        parse(
            "INSERT INTO items (id, name, qty, payload) "
            "VALUES ('a','x',1e309,'p')"
        )


def test_literal_ast_immutability_fast_path():
    assert _ast_is_immutable(Literal(5)) is True
    assert _ast_is_immutable(Literal("a")) is True
    assert _ast_is_immutable(Literal(True)) is True
    assert _ast_is_immutable(Literal(None)) is True
    assert _ast_is_immutable(Literal([1])) is False


def test_parameterized_transactional_inserts_and_commit(tmp_path):
    db, engine = _sqlite_engine(tmp_path, "txn.npz")
    try:
        engine.execute(
            "CREATE TABLE items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT NOT NULL, "
            "price REAL, qty INTEGER, name TEXT)"
        )
        engine.execute("BEGIN")
        for index in range(300):
            engine.execute(
                "INSERT INTO items (category, price, qty, name) "
                "VALUES (?, ?, ?, ?)",
                [f"c{index % 7:02d}", (index % 11) * 1.5, index % 5, f"n{index}"],
            )
        engine.execute("COMMIT")
        assert engine.execute("SELECT count(*) FROM items").rows == ((300,),)
        assert engine.execute(
            "SELECT id, category, price, qty, name FROM items "
            "WHERE id IN (1, 150, 300) ORDER BY id"
        ).rows == (
            (1, "c00", 0.0, 0, "n0"),
            (150, "c02", 9.0, 4, "n149"),
            (300, "c05", 3.0, 4, "n299"),
        )
        assert engine.execute("SELECT last_insert_rowid()").rows == ((300,),)
        assert engine.execute("SELECT changes()").rows == ((1,),)
    finally:
        engine.close_transaction()
        db.close()


def test_autoincrement_and_defaults_for_bulk_rows(tmp_path):
    db, engine = _sqlite_engine(tmp_path, "auto.npz")
    try:
        engine.execute(
            "CREATE TABLE auto ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT DEFAULT 'anon', "
            "qty INTEGER DEFAULT 7)"
        )
        engine.execute(
            "INSERT INTO auto (name) VALUES ('a'), ('b')"
        )
        assert engine.execute(
            "SELECT id, name, qty FROM auto ORDER BY id"
        ).rows == ((1, "a", 7), (2, "b", 7))
        assert engine.execute("SELECT last_insert_rowid()").rows == ((2,),)
        assert engine.execute("SELECT changes()").rows == ((2,),)

        engine.execute(
            "INSERT INTO auto (id, name, qty) VALUES "
            "(10, 'ten', DEFAULT), (11, 'eleven', 3)"
        )
        engine.execute("INSERT INTO auto (name) VALUES ('after')")
        assert engine.execute(
            "SELECT id, name, qty FROM auto WHERE id IN (10, 11, 12) ORDER BY id"
        ).rows == ((10, "ten", 7), (11, "eleven", 3), (12, "after", 7))
    finally:
        engine.close_transaction()
        db.close()


def test_conflict_update_nothing_returning_and_within_statement_rows(engine):
    engine.execute(
        "INSERT INTO items (id, name, qty, payload) VALUES "
        "('a', 'alpha', 10, 'p'), ('b', 'beta', 20, 'q')"
    )
    result = engine.execute(
        "INSERT INTO items (id, name, qty, payload) VALUES "
        "('a', 'alpha2', 2, 'p2'), ('c', 'gamma', 3, 'q2'), "
        "('c', 'gamma2', 4, 'q3') "
        "ON CONFLICT (id) DO UPDATE SET "
        "name = excluded.name, qty = qty + excluded.qty, "
        "payload = excluded.payload RETURNING id, name, qty, payload"
    )
    assert result.rows == (
        ("a", "alpha2", 12, "p2"),
        ("c", "gamma", 3, "q2"),
        ("c", "gamma2", 7, "q3"),
    )
    if engine.dialect.name == "sqlite":
        assert engine.execute("SELECT changes()").rows == ((3,),)
    assert engine.execute(
        "SELECT id, name, qty, payload FROM items ORDER BY id"
    ).rows == (
        ("a", "alpha2", 12, "p2"),
        ("b", "beta", 20, "q"),
        ("c", "gamma2", 7, "q3"),
    )

    skipped = engine.execute(
        "INSERT INTO items (id, name, qty) VALUES "
        "('a', 'ignored', 1), ('d', 'delta', 5) "
        "ON CONFLICT (id) DO NOTHING RETURNING id, name"
    )
    assert skipped.tag == "INSERT 0 1"
    assert skipped.rows == (("d", "delta"),)
    if engine.dialect.name == "sqlite":
        assert engine.execute("SELECT changes()").rows == ((1,),)


def test_plain_multi_row_duplicate_fails_without_partial_write(tmp_path):
    db, engine = _sqlite_engine(tmp_path, "dup.npz")
    try:
        engine.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT)"
        )
        engine.execute("INSERT INTO items (id, name) VALUES ('a','alpha')")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO items (id, name) VALUES "
                "('b','beta'), ('a','again'), ('c','gamma')"
            )
        assert error.value.code == "23505"
        assert engine.execute("SELECT id FROM items ORDER BY id").rows == (
            ("a",),
        )
    finally:
        engine.close_transaction()
        db.close()


def test_foreign_key_pending_rows_and_replace_cascade(tmp_path):
    db, engine = _sqlite_engine(tmp_path, "fk.npz")
    try:
        engine.execute(
            "CREATE TABLE nodes ("
            "id TEXT PRIMARY KEY, parent TEXT REFERENCES nodes(id) ON DELETE CASCADE)"
        )
        engine.execute("PRAGMA foreign_keys = ON")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO nodes (id, parent) VALUES ('a', 'missing')"
            )
        assert error.value.code == "23503"
        engine.execute(
            "INSERT INTO nodes (id, parent) VALUES ('a', NULL), ('b', 'a')"
        )
        assert engine.execute(
            "SELECT id, parent FROM nodes ORDER BY id"
        ).rows == (("a", None), ("b", "a"))

        engine.execute(
            "INSERT OR REPLACE INTO nodes (id, parent) VALUES ('a', NULL)"
        )
        assert engine.execute(
            "SELECT id, parent FROM nodes ORDER BY id"
        ).rows == (("a", None),)
    finally:
        engine.close_transaction()
        db.close()


def test_bulk_insert_triggers_fire_for_every_row(tmp_path):
    db, engine = _sqlite_engine(tmp_path, "trigger.npz")
    try:
        engine.execute(
            "CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT, audit TEXT)"
        )
        engine.execute(
            "CREATE TRIGGER audit_insert AFTER INSERT ON items "
            "BEGIN UPDATE items SET audit = upper(NEW.name) WHERE id = NEW.id; END"
        )
        engine.execute(
            "INSERT INTO items (id, name) VALUES "
            "('a', 'alpha'), ('b', 'beta')"
        )
        assert engine.execute(
            "SELECT id, name, audit FROM items ORDER BY id"
        ).rows == (("a", "alpha", "ALPHA"), ("b", "beta", "BETA"))
    finally:
        engine.close_transaction()
        db.close()


def test_returning_keeps_row_shape_without_payload_aliases(engine):
    result = engine.execute(
        "INSERT INTO items (id, name, qty, payload) VALUES "
        "('r1', 'one', 1, 'x'), ('r2', 'two', 2, 'y') "
        "RETURNING id, name, qty, payload"
    )
    assert result.rows == (("r1", "one", 1, "x"), ("r2", "two", 2, "y"))
    assert result.tag == "INSERT 0 2"
