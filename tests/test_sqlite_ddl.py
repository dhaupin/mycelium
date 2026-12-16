"""SQ2: SQLite CREATE TABLE and DROP TABLE over Mycelium snapshots."""

from __future__ import annotations

import json

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError


def _open(path, **options):
    return MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        **options,
    )


def _populate(db):
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})


def _create_sql():
    return (
        "CREATE TABLE documents ("
        "id TEXT PRIMARY KEY, embedding BLOB, tenant TEXT, "
        "title VARCHAR(255), price INTEGER)"
    )


def test_create_table_insert_select_and_reopen(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = _open(path)
    catalog = Catalog.from_store(db)
    engine = Engine(db, catalog, dialect="sqlite")
    assert engine.execute(_create_sql()).tag == "CREATE TABLE"
    assert [column.name for column in catalog.table("documents").columns] == [
        "id",
        "embedding",
        "tenant",
        "title",
        "price",
    ]
    assert engine.execute(
        "INSERT INTO documents (id, embedding, tenant, title, price) "
        "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', '10')"
    ).tag == "INSERT 0 1"
    assert engine.execute(
        "SELECT id, title, price FROM documents"
    ).rows == (("a", "alpha", 10),)
    assert path.with_name(f"{path.name}.schema.json").is_file()
    db.close()

    reopened = _open(path)
    try:
        catalog = Catalog.from_store(reopened)
        table = catalog.table("documents")
        assert table.declared is True
        assert table.key == "id"
        assert table.vector == "embedding"
        engine = Engine(reopened, catalog, dialect="sqlite")
        assert engine.execute(
            "SELECT id, price FROM documents"
        ).rows == (("a", 10),)
        assert engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('b', '[0,1,0,0]', 't1', 'beta', 20)"
        ).tag == "INSERT 0 1"
    finally:
        reopened.close()


def test_create_table_adopts_inferred_schema_and_rejects_duplicate(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        _populate(db)
        catalog = Catalog.from_store(db)
        engine = Engine(db, catalog, dialect="sqlite")
        assert catalog.table("documents").declared is False
        assert engine.execute(_create_sql()).tag == "CREATE TABLE"
        assert catalog.table("documents").declared is True
        assert engine.execute(
            "SELECT id FROM documents ORDER BY id"
        ).rows == (("a",), ("b",))
        assert engine.execute(
            "CREATE TABLE IF NOT EXISTS documents (id TEXT PRIMARY KEY, embedding BLOB)"
        ).tag == "CREATE TABLE"
        with pytest.raises(SQLError) as error:
            engine.execute("CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB)")
        assert error.value.code == "42P07"
        assert "already exists" in str(error.value)
    finally:
        db.close()


def test_create_table_requires_text_key_and_allows_vectorless(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE documents (id REAL PRIMARY KEY, embedding BLOB)"
            )
        assert error.value.code == "0A000"
        assert engine.execute(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, title TEXT)"
        ).tag == "CREATE TABLE"
        assert engine.execute(
            "INSERT INTO notes (id, title) VALUES ('a', 'alpha')"
        ).tag == "INSERT 0 1"
        assert engine.execute("SELECT id, title FROM notes").rows == (("a", "alpha"),)
        assert engine.execute("SELECT * FROM notes").rows == (("a", "alpha"),)
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE other (id TEXT PRIMARY KEY, a BLOB, b BLOB)"
            )
        assert error.value.code == "42601"
    finally:
        db.close()


def test_create_table_accepts_table_level_primary_key(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        assert engine.execute(
            "CREATE TABLE documents ("
            "id TEXT, embedding BLOB, title TEXT, PRIMARY KEY (id))"
        ).tag == "CREATE TABLE"
        assert engine.catalog.table("documents").key == "id"
        assert engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'alpha')"
        ).tag == "INSERT 0 1"
    finally:
        db.close()


def test_create_table_allows_second_table(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        assert engine.execute(
            "CREATE TABLE notes (id TEXT PRIMARY KEY, embedding BLOB, title TEXT)"
        ).tag == "CREATE TABLE"
        assert engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB, title TEXT)"
        ).tag == "CREATE TABLE"
        engine.execute(
            "INSERT INTO notes (id, embedding, title) VALUES ('n', '[1,0,0,0]', 'note')"
        )
        engine.execute(
            "INSERT INTO documents (id, embedding, title) VALUES ('d', '[0,1,0,0]', 'doc')"
        )
        assert engine.execute("SELECT id FROM notes").rows == (("n",),)
        assert engine.execute("SELECT id FROM documents").rows == (("d",),)
    finally:
        db.close()


def test_not_null_is_enforced_for_declared_schema(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        engine.execute(
            "CREATE TABLE documents ("
            "id TEXT PRIMARY KEY, embedding BLOB, tenant TEXT NOT NULL)"
        )
        with pytest.raises(SQLError) as error:
            engine.execute(
                "INSERT INTO documents (id, embedding) VALUES ('a', '[1,0,0,0]')"
            )
        assert error.value.code == "23502"
        engine.execute(
            "INSERT INTO documents (id, embedding, tenant) "
            "VALUES ('a', '[1,0,0,0]', 't1')"
        )
        with pytest.raises(SQLError) as error:
            engine.execute("UPDATE documents SET tenant = NULL WHERE id = 'a'")
        assert error.value.code == "23502"
    finally:
        db.close()


def test_drop_table_clears_rows_and_schema(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = _open(path)
    try:
        engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
        engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB, title TEXT)"
        )
        engine.execute(
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('a', '[1,0,0,0]', 'alpha')"
        )
        assert len(db) == 1
        assert engine.execute("DROP TABLE documents").tag == "DROP TABLE"
        assert len(db) == 0
        assert "documents" not in engine.catalog.tables
        schema = path.with_name(f"{path.name}.schema.json")
        assert json.loads(schema.read_text(encoding="utf-8"))["dropped"] is True
        assert engine.execute("DROP TABLE IF EXISTS documents").tag == "DROP TABLE"
        with pytest.raises(SQLError) as error:
            engine.execute("DROP TABLE documents")
        assert error.value.code == "42P01"
    finally:
        db.close()

    reopened = _open(path)
    try:
        assert "documents" not in Catalog.from_store(reopened).tables
    finally:
        reopened.close()


def test_ddl_is_shared_across_dialects(tmp_path):
    for dialect in ("postgres", "mysql"):
        db = _open(tmp_path / f"{dialect}.npz")
        try:
            engine = Engine(db, Catalog.from_store(db), dialect=dialect)
            assert engine.execute(_create_sql()).tag == "CREATE TABLE"
            assert engine.execute("DROP TABLE documents").tag == "DROP TABLE"
        finally:
            db.close()


def test_ddl_rejects_read_only_and_transactions(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = _open(path)
    _populate(db)
    db.close()
    readonly = _open(path, readonly=True)
    try:
        engine = Engine(readonly, Catalog.from_store(readonly), dialect="sqlite")
        with pytest.raises(SQLError) as error:
            engine.execute(_create_sql())
        assert error.value.code == "25006"
    finally:
        readonly.close()

    writable = _open(path)
    try:
        engine = Engine(writable, Catalog.from_store(writable), dialect="sqlite")
        engine.execute("BEGIN")
        with pytest.raises(SQLError) as error:
            engine.execute(_create_sql())
        assert error.value.code == "0A000"
        engine.execute("ROLLBACK")
    finally:
        writable.close()


def test_catalog_rejects_malformed_schema(tmp_path):
    path = tmp_path / "sqlite.npz"
    db = _open(path)
    db.close()
    schema = path.with_name(f"{path.name}.schema.json")
    schema.write_text(json.dumps({"version": 1, "table": "documents"}), encoding="utf-8")
    reopened = _open(path)
    try:
        with pytest.raises(ValueError, match="cannot read SQL schema"):
            Catalog.from_store(reopened)
    finally:
        reopened.close()
