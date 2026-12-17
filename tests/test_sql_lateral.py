"""LATERAL derived-table joins."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


@pytest.fixture(params=("postgres", "mysql"))
def engine(request, tmp_path):
    db = MyceliumDB.open(
        tmp_path / f"lateral-{request.param}.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    engine = Engine(db, Catalog.from_store(db), dialect=request.param)
    engine.execute("CREATE TABLE authors (id TEXT PRIMARY KEY, name TEXT)")
    engine.execute("CREATE TABLE books (id TEXT PRIMARY KEY, author_id TEXT, title TEXT)")
    engine.execute("INSERT INTO authors VALUES ('a1', 'Ada')")
    engine.execute("INSERT INTO authors VALUES ('a2', 'Grace')")
    engine.execute("INSERT INTO books VALUES ('b1', 'a1', 'A')")
    engine.execute("INSERT INTO books VALUES ('b2', 'a1', 'B')")
    engine.execute("INSERT INTO books VALUES ('b3', 'a1', 'C')")
    engine.execute("INSERT INTO books VALUES ('b4', 'a2', 'D')")
    try:
        yield engine
    finally:
        db.close()


def test_cross_join_lateral(engine):
    rows = engine.execute(
        "SELECT a.id, x.title FROM authors AS a "
        "CROSS JOIN LATERAL ("
        "SELECT b.title FROM books AS b WHERE b.author_id = a.id "
        "ORDER BY b.title LIMIT 2"
        ") AS x ORDER BY a.id, x.title"
    ).rows
    assert rows == (("a1", "A"), ("a1", "B"), ("a2", "D"))


def test_left_join_lateral_keeps_unmatched(engine):
    engine.execute("INSERT INTO authors VALUES ('a3', 'Linus')")
    rows = engine.execute(
        "SELECT a.id, x.title FROM authors AS a "
        "LEFT JOIN LATERAL ("
        "SELECT b.title FROM books AS b WHERE b.author_id = a.id"
        ") AS x ON true ORDER BY a.id, x.title"
    ).rows
    assert rows == (
        ("a1", "A"),
        ("a1", "B"),
        ("a1", "C"),
        ("a2", "D"),
        ("a3", None),
    )


def test_lateral_subquery_can_aggregate(engine):
    rows = engine.execute(
        "SELECT a.id, x.total FROM authors AS a "
        "CROSS JOIN LATERAL ("
        "SELECT count(*) AS total FROM books AS b WHERE b.author_id = a.id"
        ") AS x ORDER BY a.id"
    ).rows
    assert rows == (("a1", 3), ("a2", 1))


def test_lateral_is_rejected_by_sqlite(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "lateral-sqlite.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        with pytest.raises(SQLSyntaxError, match="LATERAL"):
            engine.execute(
                "SELECT * FROM authors CROSS JOIN LATERAL (SELECT 1) AS x"
            )
    finally:
        db.close()
