"""An unqualified key column keeps the affinity its declaration gives it."""

from __future__ import annotations

import pathlib

import pytest

from mycelium_ext.connectors import get_connector


@pytest.fixture()
def session(tmp_path: pathlib.Path):
    connection = get_connector("embedded").connect(tmp_path / "affinity.npz", dim=4)
    connection.execute(
        "CREATE TABLE items (id INTEGER PRIMARY KEY, code TEXT NOT NULL, name TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO items (id, code, name) VALUES "
        "(1, 'a', 'a'), (2, 'b', 'b'), (10, 'c', 'c')"
    )
    try:
        yield connection
    finally:
        connection.close()


def rows(session, sql: str) -> list[tuple]:
    return sorted(session.execute(sql).rows, key=lambda row: row[0])


def test_a_text_literal_against_an_integer_key_takes_the_integer_affinity(session):
    # SQLite applies the column's numeric affinity to a text operand, so '2'
    # compares as the number 2 rather than as text that never equals an integer.
    assert rows(session, "SELECT id FROM items WHERE id = '2'") == [(2,)]
    assert rows(session, "SELECT id FROM items WHERE id IN ('10')") == [(10,)]
    assert rows(session, "SELECT id FROM items WHERE id > '1'") == [(2,), (10,)]


def test_text_that_is_not_a_number_never_matches_an_integer_key(session):
    assert session.execute("SELECT id FROM items WHERE id = 'abc'").rows == ()


def test_a_text_key_still_compares_as_text(session):
    assert rows(session, "SELECT id FROM items WHERE code = 'b'") == [(2,)]
    assert session.execute("SELECT id FROM items WHERE code = 2").rows == ()


def test_a_write_predicate_sees_the_same_affinity(session):
    assert session.execute("UPDATE items SET name = 'z' WHERE id = '2'").tag == "UPDATE 1"
    assert rows(session, "SELECT id FROM items WHERE name = 'z'") == [(2,)]


def test_the_default_documents_table_does_not_make_a_declared_name_ambiguous(session):
    # documents.id is untyped; the declared INTEGER on items.id is the stronger
    # claim, so the bare name resolves instead of being dropped as ambiguous.
    engine = session.engine
    assert engine._column_affinity("id") == "INTEGER"
    assert engine._column_affinity("items.id") == "INTEGER"
    assert engine._column_affinity("documents.id") == "TEXT"


def test_two_declared_affinities_that_disagree_stay_ambiguous(session):
    session.execute("CREATE TABLE other (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    engine = session.engine
    engine._affinity_cache = None
    assert engine._column_affinity("id") is None
    assert engine._column_affinity("other.id") == "TEXT"


def test_a_real_literal_text_operand_reaches_the_integer_key(session):
    # The storage key for an INTEGER key is the number's text, so '2.0' names no
    # key until numeric affinity turns it into the number 2.
    assert rows(session, "SELECT id FROM items WHERE id = '2.0'") == [(2,)]
    assert rows(session, "SELECT id FROM items WHERE id = ' 2 '") == [(2,)]
    assert rows(session, "SELECT id FROM items WHERE id = 2.0") == [(2,)]
    assert session.execute("UPDATE items SET name = 'z' WHERE id = '2.0'").tag == "UPDATE 1"
    assert rows(session, "SELECT id FROM items WHERE name = 'z'") == [(2,)]


@pytest.mark.parametrize("dialect", ["postgres", "mysql"])
def test_a_dialect_key_read_uses_its_own_literal_rule(session, dialect):
    from mycelium_ext.adapters.sql.executor import Engine

    engine = Engine(session.engine.db, session.engine.catalog, dialect=dialect)
    assert sorted(engine.execute("SELECT id FROM items WHERE id = '2'").rows) == [(2,)]
    if dialect == "postgres":
        with pytest.raises(Exception) as error:
            engine.execute("SELECT id FROM items WHERE id = '2.0'")
        assert getattr(error.value, "code", None) == "22P02"
    else:
        assert sorted(engine.execute("SELECT id FROM items WHERE id = '2.0'").rows) == [(2,)]
