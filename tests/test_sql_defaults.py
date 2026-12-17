"""DEFAULT VALUES and DEFAULT expressions across dialects."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


@pytest.fixture(params=("postgres", "mysql", "sqlite"))
def engine(request, tmp_path):
    db = MyceliumDB.open(
        tmp_path / f"defaults-{request.param}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect=request.param)
    engine.execute(
        "CREATE TABLE items ("
        "id TEXT PRIMARY KEY DEFAULT 'd', "
        "name TEXT DEFAULT 'anon', "
        "qty INTEGER DEFAULT 0)"
    )
    engine.execute("CREATE TABLE plain (id TEXT PRIMARY KEY, note TEXT)")
    try:
        yield engine
    finally:
        db.close()


def test_insert_default_values_and_default_expressions(engine):
    engine.execute("INSERT INTO items DEFAULT VALUES")
    engine.execute("INSERT INTO items (id, name) VALUES ('a', DEFAULT)")
    engine.execute("INSERT INTO items (id) VALUES ('b')")
    engine.execute("INSERT INTO items (id, qty) VALUES ('c', DEFAULT)")
    assert engine.execute(
        "SELECT id, name, qty FROM items ORDER BY id"
    ).rows == (
        ("a", "anon", 0),
        ("b", "anon", 0),
        ("c", "anon", 0),
        ("d", "anon", 0),
    )


def test_update_default_and_returning(engine):
    engine.execute("INSERT INTO items (id, name) VALUES ('a', 'custom')")
    engine.execute("UPDATE items SET name = DEFAULT WHERE id = 'a'")
    assert engine.execute("SELECT name FROM items WHERE id = 'a'").rows == (("anon",),)
    if engine.dialect.name == "mysql":
        engine.execute("INSERT INTO items (id, name) VALUES ('b', DEFAULT)")
        assert engine.execute(
            "SELECT name FROM items WHERE id = 'b'"
        ).rows == (("anon",),)
    else:
        result = engine.execute(
            "INSERT INTO items (id, name) VALUES ('b', DEFAULT) RETURNING id, name"
        )
        assert result.rows == (("b", "anon"),)
        assert result.tag == "INSERT 0 1"


def test_default_without_a_declared_default_is_null(engine):
    engine.execute("INSERT INTO plain (id, note) VALUES ('x', DEFAULT)")
    assert engine.execute("SELECT note FROM plain WHERE id = 'x'").rows == ((None,),)
    engine.execute("UPDATE plain SET note = DEFAULT WHERE id = 'x'")
    assert engine.execute("SELECT note FROM plain WHERE id = 'x'").rows == ((None,),)


def test_default_values_keeps_key_uniqueness(engine):
    engine.execute("INSERT INTO items DEFAULT VALUES")
    with pytest.raises(SQLError, match="duplicate key"):
        engine.execute("INSERT INTO items DEFAULT VALUES")


def test_default_outside_a_write_is_rejected(engine):
    with pytest.raises(SQLError, match="DEFAULT"):
        engine.execute("SELECT DEFAULT")
