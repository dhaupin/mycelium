"""`DEFAULT` in `INSERT ... VALUES` (T445-SQL-P17Q2).

The keyword already resolved through the column default on every write path;
this file pins that behaviour across the three dialects so a later change to
the INSERT path cannot drop it silently.
"""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine

CREATE = (
    "CREATE TABLE t (id TEXT PRIMARY KEY, v VECTOR(2),"
    " n INTEGER DEFAULT 7, s TEXT DEFAULT 'dflt')"
)


def _engine(tmp_path, dialect):
    db = MyceliumDB.open(
        tmp_path / "defaults.npz",
        dim=2,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put_many(["a"], [[1.0, 0.0]], [{"n": 1}])
    engine = Engine(db, Catalog.from_store(db), dialect=dialect)
    engine.execute(CREATE)
    return db, engine


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_default_uses_the_column_default(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        engine.execute(
            "INSERT INTO t (id, v, n, s) VALUES ('a', '[1,0]', DEFAULT, DEFAULT)"
        )
        assert engine.execute("SELECT n, s FROM t").rows == ((7, "dflt"),)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_an_omitted_column_uses_the_same_default(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        engine.execute("INSERT INTO t (id, v) VALUES ('a', '[1,0]')")
        assert engine.execute("SELECT n, s FROM t").rows == ((7, "dflt"),)
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_default_mixes_with_values_in_one_multi_row_insert(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        engine.execute(
            "INSERT INTO t (id, v, n, s) VALUES"
            " ('a', '[1,0]', 1, 'x'),"
            " ('b', '[0,1]', DEFAULT, DEFAULT)"
        )
        assert engine.execute("SELECT id, n, s FROM t ORDER BY id").rows == (
            ("a", 1, "x"),
            ("b", 7, "dflt"),
        )
    finally:
        db.close()


@pytest.mark.parametrize("dialect", ("postgres", "mysql", "sqlite"))
def test_update_set_default_restores_the_default(tmp_path, dialect):
    db, engine = _engine(tmp_path, dialect)
    try:
        engine.execute("INSERT INTO t (id, v, n) VALUES ('a', '[1,0]', 3)")
        engine.execute("UPDATE t SET n = DEFAULT WHERE id = 'a'")
        assert engine.execute("SELECT n FROM t").rows == ((7,),)
    finally:
        db.close()


def test_default_on_a_not_null_column_without_a_default_fails(tmp_path):
    db, engine = _engine(tmp_path, "sqlite")
    try:
        with pytest.raises(SQLError) as excinfo:
            engine.execute("INSERT INTO t (id, v, s) VALUES (DEFAULT, '[1,0]', 'x')")
        assert excinfo.value.code == "23502"
    finally:
        db.close()


def test_default_is_not_allowed_in_a_select_list(tmp_path):
    db, engine = _engine(tmp_path, "postgres")
    try:
        engine.execute("INSERT INTO t (id, v) VALUES ('a', '[1,0]')")
        with pytest.raises(SQLError) as excinfo:
            engine.execute("SELECT DEFAULT FROM t")
        assert excinfo.value.code == "42601"
    finally:
        db.close()
