"""SQLite recursive trigger behavior and PRAGMA."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def open_engine(path):
    db = MyceliumDB.open(
        path, dim=2, compact=False, auto_flush=False, log=False, fsync=False
    )
    return db, Engine(db, Catalog.from_store(db), dialect="sqlite")


def test_recursive_triggers_default_off_and_toggle(tmp_path):
    db, sql = open_engine(tmp_path / "recursive.npz")
    other_db, other = open_engine(tmp_path / "other.npz")
    try:
        sql.execute("CREATE TABLE t (id TEXT PRIMARY KEY, n INT)")
        sql.execute("CREATE TABLE log (n INT PRIMARY KEY)")
        sql.execute(
            "CREATE TRIGGER a AFTER UPDATE ON t WHEN NEW.n < 5 "
            "BEGIN INSERT INTO log(n) VALUES (NEW.n); END"
        )
        sql.execute(
            "CREATE TRIGGER b AFTER INSERT ON log "
            "BEGIN UPDATE t SET n = NEW.n + 1 WHERE id = 'x'; END"
        )
        sql.execute("INSERT INTO t VALUES ('x', 0)")
        sql.execute("UPDATE t SET n = 1 WHERE id = 'x'")
        assert sql.execute("SELECT n FROM t").rows == ((2,),)
        assert sql.execute("SELECT count(*) FROM log").rows == ((1,),)
        assert sql.execute("PRAGMA recursive_triggers").rows == ((0,),)
        assert other.execute("PRAGMA recursive_triggers").rows == ((0,),)

        clone = sql.fork()
        try:
            assert clone.execute("PRAGMA recursive_triggers = ON").rows == ()
            assert clone.execute("PRAGMA recursive_triggers").rows == ((1,),)
        finally:
            clone.close_transaction()
        assert sql.execute("PRAGMA recursive_triggers").rows == ((0,),)

        sql.execute("PRAGMA recursive_triggers = ON")
        sql.execute("DELETE FROM log")
        sql.execute("UPDATE t SET n = 1 WHERE id = 'x'")
        assert sql.execute("SELECT n FROM t").rows == ((5,),)
        assert sql.execute("SELECT count(*) FROM log").rows == ((4,),)
    finally:
        sql.close_transaction()
        db.close()
        other.close_transaction()
        other_db.close()


def test_recursive_triggers_rejects_bad_values(tmp_path):
    db, sql = open_engine(tmp_path / "recursive_bad.npz")
    try:
        with pytest.raises(SQLError) as error:
            sql.execute("PRAGMA recursive_triggers = maybe")
        assert error.value.code == "22023"
    finally:
        sql.close_transaction()
        db.close()
