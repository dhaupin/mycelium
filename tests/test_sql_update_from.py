"""UPDATE ... FROM and DELETE ... USING compatibility."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture(params=("postgres", "sqlite"))
def engine(request, tmp_path):
    db = MyceliumDB.open(
        tmp_path / f"update-from-{request.param}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect=request.param)
    engine.execute(
        "CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT, price INTEGER)"
    )
    engine.execute(
        "CREATE TABLE incoming (id TEXT PRIMARY KEY, name TEXT, price INTEGER)"
    )
    engine.execute("INSERT INTO items VALUES ('a', 'old-a', 1)")
    engine.execute("INSERT INTO items VALUES ('b', 'old-b', 2)")
    engine.execute("INSERT INTO items VALUES ('c', 'old-c', 3)")
    engine.execute("INSERT INTO incoming VALUES ('a', 'new-a', 10)")
    engine.execute("INSERT INTO incoming VALUES ('c', 'new-c', 30)")
    try:
        yield engine
    finally:
        db.close()


def test_update_from_matches_only_source_rows(engine):
    result = engine.execute(
        "UPDATE items SET name = incoming.name, price = incoming.price "
        "FROM incoming WHERE items.id = incoming.id"
    )
    assert result.tag == "UPDATE 2"
    assert engine.execute("SELECT id, name, price FROM items ORDER BY id").rows == (
        ("a", "new-a", 10),
        ("b", "old-b", 2),
        ("c", "new-c", 30),
    )


def test_update_from_returning(engine):
    if engine.dialect.name == "sqlite":
        result = engine.execute(
            "UPDATE items SET price = incoming.price FROM incoming "
            "WHERE items.id = incoming.id AND incoming.id = 'a' RETURNING id, price"
        )
        assert result.rows == (("a", 10),)
        assert result.tag == "UPDATE 1"
    else:
        result = engine.execute(
            "UPDATE items SET price = incoming.price FROM incoming "
            "WHERE items.id = incoming.id AND incoming.id = 'a' RETURNING id, price"
        )
        assert result.rows == (("a", 10),)
        assert result.tag == "UPDATE 1"


def test_delete_using_is_postgres_only(engine):
    if engine.dialect.name == "sqlite":
        with pytest.raises(SQLSyntaxError, match="USING"):
            engine.execute(
                "DELETE FROM items USING incoming WHERE items.id = incoming.id"
            )
        return
    result = engine.execute(
        "DELETE FROM items USING incoming WHERE items.id = incoming.id RETURNING id"
    )
    assert result.rows == (("a",), ("c",))
    assert result.tag == "DELETE 2"
    assert engine.execute("SELECT id FROM items ORDER BY id").rows == (("b",),)


def test_update_from_is_rejected_by_mysql(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "update-from-mysql.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect="mysql")
    try:
        engine.execute("CREATE TABLE items (id TEXT PRIMARY KEY, name TEXT)")
        engine.execute("CREATE TABLE incoming (id TEXT PRIMARY KEY, name TEXT)")
        with pytest.raises(SQLSyntaxError, match="UPDATE ... FROM"):
            engine.execute(
                "UPDATE items SET name = incoming.name FROM incoming "
                "WHERE items.id = incoming.id"
            )
    finally:
        db.close()
