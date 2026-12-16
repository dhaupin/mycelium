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


def engine_for(db, **kwargs):
    return Engine(db, Catalog.from_store(db), dialect="sqlite", **kwargs)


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
        assert engine.execute("PRAGMA synchronous = FULL").rows == ()
        assert engine.execute("PRAGMA synchronous").rows == ((2,),)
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
        assert engine.execute("PRAGMA synchronous").rows == ((2,),)
        assert engine.execute("PRAGMA foreign_keys").rows == ((0,),)
    finally:
        engine.close_transaction()
        db.close()


def test_synchronous_is_connection_local_and_maps_to_fsync(tmp_path):
    path = tmp_path / "sync.npz"
    db = make_db(path)
    first = engine_for(db, allow_unsafe_fsync=True)
    second = engine_for(db)
    try:
        assert first.execute("PRAGMA synchronous = OFF").rows == ()
        assert first.execute("PRAGMA synchronous").rows == ((0,),)
        assert db.store.fsync is False
        assert second.execute("PRAGMA synchronous").rows == ((2,),)
        assert second.execute("PRAGMA synchronous = FULL").rows == ()
        assert db.store.fsync is True
    finally:
        first.close_transaction()
        second.close_transaction()
        db.close()


def test_synchronous_off_requires_unsafe_opt_in(tmp_path):
    db = make_db(tmp_path / "unsafe.npz")
    engine = engine_for(db)
    try:
        with pytest.raises(SQLError) as error:
            engine.execute("PRAGMA synchronous = OFF")
        assert error.value.code == "0A000"
        assert engine.execute("PRAGMA synchronous").rows == ((2,),)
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


def test_journal_mode_changes_the_storage_policy(tmp_path):
    path = tmp_path / "journal.npz"
    db = make_db(path)
    engine = engine_for(db)
    wal = path.with_name(f"{path.name}.wal")
    try:
        assert engine.execute("PRAGMA journal_mode").rows == (("wal",),)
        assert db.store.log_enabled is True
        assert db.store.auto_flush is False
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('b', '[0,1,0,0]', 'beta')"
        )
        assert wal.exists()

        assert engine.execute("PRAGMA journal_mode = DELETE").rows == (("delete",),)
        assert db.store.log_enabled is False
        assert db.store.auto_flush is True
        assert not wal.exists()

        assert engine.execute("PRAGMA journal_mode = TRUNCATE").rows == (("truncate",),)
        assert wal.exists() and wal.stat().st_size == 0

        assert engine.execute("PRAGMA journal_mode = PERSIST").rows == (("persist",),)
        assert wal.exists() and wal.stat().st_size == 0

        assert engine.execute("PRAGMA journal_mode = MEMORY").rows == (("memory",),)
        assert db.store.log_enabled is False
        assert not wal.exists()

        assert engine.execute("PRAGMA journal_mode = OFF").rows == (("off",),)
        assert db.store.log_enabled is False
        assert not wal.exists()

        assert engine.execute("PRAGMA journal_mode = WAL").rows == (("wal",),)
        assert db.store.log_enabled is True
        assert db.store.auto_flush is False
    finally:
        engine.close_transaction()
        db.close()


def test_journal_mode_is_persisted_and_reapplied(tmp_path):
    path = tmp_path / "journal-persist.npz"
    db = make_db(path)
    engine = engine_for(db)
    try:
        assert engine.execute("PRAGMA journal_mode = DELETE").rows == (("delete",),)
        assert db.store.log_enabled is False
    finally:
        engine.close_transaction()
        db.close()

    db = make_db(path)
    engine = engine_for(db)
    try:
        assert engine.execute("PRAGMA journal_mode").rows == (("delete",),)
        assert db.store.log_enabled is False
        assert db.store.auto_flush is True
        assert not path.with_name(f"{path.name}.wal").exists()
    finally:
        engine.close_transaction()
        db.close()


def test_synchronous_normal_is_conservative_fsync(tmp_path):
    db = make_db(tmp_path / "normal.npz")
    engine = engine_for(db)
    try:
        assert engine.execute("PRAGMA synchronous = NORMAL").rows == ()
        assert db.store.fsync is True
        assert engine.execute("PRAGMA synchronous = FULL").rows == ()
        assert db.store.fsync is True
        assert engine.execute("PRAGMA synchronous = EXTRA").rows == ()
        assert db.store.fsync is True
    finally:
        engine.close_transaction()
        db.close()


def test_journal_mode_switch_flushes_acknowledged_writes(tmp_path):
    path = tmp_path / "journal-flush.npz"
    db = make_db(path)
    engine = engine_for(db)
    try:
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('b', '[0,1,0,0]', 'beta')"
        )
        assert engine.execute("PRAGMA journal_mode = DELETE").rows == (("delete",),)
        assert not path.with_name(f"{path.name}.wal").exists()
    finally:
        engine.close_transaction()
        db.close()

    db = make_db(path)
    engine = engine_for(db)
    try:
        assert engine.execute("SELECT id FROM documents ORDER BY id").rows == (
            ("a",),
            ("b",),
        )
    finally:
        engine.close_transaction()
        db.close()


def test_legacy_alter_table_is_connection_local_and_controls_view_rewrites(
    tmp_path,
):
    db = make_db(tmp_path / "legacy.npz")
    first = engine_for(db)
    second = engine_for(db)
    try:
        assert first.execute("PRAGMA legacy_alter_table").rows == ((0,),)
        assert first.execute("PRAGMA legacy_alter_table = ON").rows == ()
        assert first.execute("PRAGMA legacy_alter_table").rows == ((1,),)
        assert second.execute("PRAGMA legacy_alter_table").rows == ((0,),)
        clone = first.fork()
        try:
            assert clone.execute("PRAGMA legacy_alter_table").rows == ((1,),)
        finally:
            clone.close_transaction()
        assert first.execute("PRAGMA legacy_alter_table = 0").rows == ()
        assert first.execute("PRAGMA legacy_alter_table").rows == ((0,),)
        with pytest.raises(SQLError) as error:
            first.execute("PRAGMA legacy_alter_table = maybe")
        assert error.value.code == "22023"

        first.execute("CREATE TABLE t (id TEXT PRIMARY KEY)")
        first.execute("CREATE VIEW v AS SELECT id FROM t")
        first.execute("PRAGMA legacy_alter_table = ON")
        first.execute("ALTER TABLE t RENAME TO t2")
        assert first.catalog.views["v"].sql == "CREATE VIEW v AS SELECT id FROM t"
        with pytest.raises(SQLError) as missing:
            first.execute("SELECT * FROM v")
        assert missing.value.code == "42P01"

        first.execute("PRAGMA legacy_alter_table = OFF")
        first.execute("CREATE TABLE u (id TEXT PRIMARY KEY)")
        first.execute("INSERT INTO u VALUES ('a')")
        first.execute("CREATE VIEW w AS SELECT id FROM u")
        first.execute("ALTER TABLE u RENAME TO u2")
        assert first.catalog.views["w"].sql == "CREATE VIEW w AS SELECT id FROM u2"
        assert first.execute("SELECT * FROM w").rows == (("a",),)
    finally:
        first.close_transaction()
        second.close_transaction()
        db.close()
