"""SQ12: durable SQLite PRAGMA setters."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def make_db(path, readonly=False):
    if not path.exists():
        db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        db.put("a", [1, 0, 0, 0], {"title": "alpha"})
        db.close()
    return MyceliumDB.open(path, dim=4, readonly=readonly)


def engine_for(db):
    return Engine(db, Catalog.from_store(db), dialect="sqlite")


def test_pragma_setters_persist_across_reopen(tmp_path):
    path = tmp_path / "pragmas.npz"
    db = make_db(path)
    engine = engine_for(db)
    try:
        assert engine.execute("PRAGMA user_version = 7").rows == ()
        assert engine.execute("PRAGMA application_id = 12345").rows == ()
        assert engine.execute("PRAGMA journal_mode = WAL").rows == (("wal",),)
        assert engine.execute("PRAGMA synchronous = NORMAL").rows == ()
        assert engine.execute("PRAGMA foreign_keys = ON").rows == ()
        assert engine.execute("PRAGMA user_version").rows == ((7,),)
        assert engine.execute("PRAGMA application_id").rows == ((12345,),)
        assert engine.execute("PRAGMA journal_mode").rows == (("wal",),)
        assert engine.execute("PRAGMA synchronous").rows == ((1,),)
        assert engine.execute("PRAGMA foreign_keys").rows == ((1,),)
        assert engine.execute("PRAGMA main.user_version").rows == ((7,),)
    finally:
        engine.close_transaction()
        db.close()

    sidecar = path.with_name(f"{path.name}.pragma.json")
    assert sidecar.exists()
    assert not path.with_name(f"{path.name}.schema.json").exists()

    db = make_db(path, readonly=True)
    engine = engine_for(db)
    try:
        assert engine.execute("PRAGMA user_version").rows == ((7,),)
        assert engine.execute("PRAGMA application_id").rows == ((12345,),)
        assert engine.execute("PRAGMA journal_mode").rows == (("wal",),)
        assert engine.execute("PRAGMA synchronous").rows == ((1,),)
        assert engine.execute("PRAGMA foreign_keys").rows == ((1,),)
    finally:
        engine.close_transaction()
        db.close()


def test_pragma_setters_validate_values(tmp_path):
    db = make_db(tmp_path / "invalid.npz")
    engine = engine_for(db)
    try:
        cases = (
            ("PRAGMA user_version = 'x'", "22023"),
            ("PRAGMA user_version = 2147483648", "22003"),
            ("PRAGMA application_id = 1.5", "22023"),
            ("PRAGMA journal_mode = 'bogus'", "22023"),
            ("PRAGMA synchronous = 9", "22023"),
            ("PRAGMA foreign_keys = maybe", "22023"),
            ("PRAGMA schema_version = 2", "0A000"),
        )
        for sql, code in cases:
            with pytest.raises(SQLError) as error:
                engine.execute(sql)
            assert error.value.code == code
        assert engine.execute("PRAGMA user_version").rows == ((0,),)
    finally:
        engine.close_transaction()
        db.close()


def test_pragma_setters_reject_readonly_and_transactions(tmp_path):
    path = tmp_path / "readonly.npz"
    db = make_db(path)
    engine = engine_for(db)
    engine.execute("BEGIN")
    try:
        with pytest.raises(SQLError) as error:
            engine.execute("PRAGMA user_version = 7")
        assert error.value.code == "0A000"
    finally:
        engine.execute("ROLLBACK")
        engine.close_transaction()
        db.close()

    db = make_db(path, readonly=True)
    engine = engine_for(db)
    try:
        with pytest.raises(SQLError) as error:
            engine.execute("PRAGMA user_version = 7")
        assert error.value.code == "25006"
    finally:
        engine.close_transaction()
        db.close()


def test_attached_pragmas_are_read_only(tmp_path):
    main = tmp_path / "main.npz"
    other = tmp_path / "other.npz"
    make_db(main)
    db = make_db(other)
    engine = engine_for(db)
    try:
        engine.execute("PRAGMA user_version = 9")
    finally:
        engine.close_transaction()
        db.close()

    db = make_db(main)
    engine = engine_for(db)
    try:
        engine.execute("ATTACH DATABASE ? AS other", [str(other)])
        assert engine.execute("PRAGMA other.user_version").rows == ((9,),)
        with pytest.raises(SQLError) as error:
            engine.execute("PRAGMA other.user_version = 10")
        assert error.value.code == "0A000"
    finally:
        engine.catalog.close_attached()
        engine.close_transaction()
        db.close()


def test_malformed_pragma_sidecar_fails_closed(tmp_path):
    path = tmp_path / "bad-pragmas.npz"
    db = make_db(path)
    try:
        sidecar = path.with_name(f"{path.name}.pragma.json")
        sidecar.write_text(
            '{"version": 1, "pragmas": {"user_version": "seven"}}\n',
            encoding="utf-8",
        )
        with pytest.raises(ValueError, match="cannot read SQL pragmas"):
            engine_for(db)
    finally:
        db.close()
