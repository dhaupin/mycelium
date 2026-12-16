"""Completion coverage for PostgreSQL, MySQL, and SQLite grammar slices."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine, SQLError
from mycelium_ext.adapters.sql.parser import SQLSyntaxError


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


def _seed(db):
    db.put(
        "a",
        [1, 0, 0, 0],
        {
            "tenant": "t1",
            "title": "alpha",
            "price": 10,
            "doc": {"a": 1, "b": [2, 3]},
        },
    )
    db.put(
        "b",
        [0, 1, 0, 0],
        {
            "tenant": "t1",
            "title": "beta",
            "price": 20,
            "doc": {"a": 2, "b": [4]},
        },
    )
    db.put(
        "c",
        [0, 0, 1, 0],
        {
            "tenant": "t2",
            "title": "gamma",
            "price": 30,
            "doc": {"a": 3},
        },
    )


def _engine(db, dialect):
    return Engine(db, Catalog.from_store(db), dialect=dialect)


def test_postgres_completion_grammar(tmp_path):
    db = _open(tmp_path / "postgres.npz")
    _seed(db)
    engine = _engine(db, "postgres")
    try:
        assert engine.execute(
            "SELECT id FROM documents WHERE title ILIKE 'A%' ORDER BY id"
        ).rows == (("a",),)
        assert engine.execute(
            "SELECT DISTINCT ON (tenant) tenant, id FROM documents "
            "ORDER BY tenant, price DESC"
        ).rows == (("t1", "b"), ("t2", "c"))
        assert engine.execute(
            "SELECT count(*) FILTER (WHERE price > 15) AS n FROM documents"
        ).rows == ((2,),)
        assert engine.execute(
            "SELECT id, row_number() OVER (PARTITION BY tenant ORDER BY price) "
            "AS rn FROM documents ORDER BY id"
        ).rows == (("a", 1), ("b", 2), ("c", 1))
        assert engine.execute(
            "SELECT id, sum(price) OVER (PARTITION BY tenant ORDER BY price) "
            "AS total FROM documents ORDER BY id"
        ).rows == (("a", 10), ("b", 30), ("c", 30))
    finally:
        db.close()


def test_postgres_upsert_ddl_and_index(tmp_path):
    path = tmp_path / "postgres.npz"
    db = _open(path)
    _seed(db)
    engine = _engine(db, "postgres")
    try:
        assert engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', 11) "
            "ON CONFLICT (id) DO UPDATE SET price = excluded.price"
        ).tag == "INSERT 0 1"
        assert engine.execute(
            "SELECT price FROM documents WHERE id = 'a'"
        ).rows == ((11,),)
        assert engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', 99) "
            "ON CONFLICT (id) DO NOTHING"
        ).tag == "INSERT 0 0"
        assert engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding VECTOR(4), "
            "tenant TEXT, title TEXT, price INTEGER, doc JSONB)"
        ).tag == "CREATE TABLE"
        assert engine.execute(
            "CREATE INDEX documents_tenant ON documents USING mycelium (tenant)"
        ).tag == "CREATE INDEX"
        assert engine.execute(
            "SELECT indexname FROM pg_indexes WHERE indexname = 'documents_tenant'"
        ).rows == (("documents_tenant",),)
        assert engine.execute(
            "SELECT relkind FROM pg_class WHERE relname = 'documents_tenant'"
        ).rows == (("i",),)
        assert engine.execute(
            "SELECT attname, attnum FROM pg_attribute "
            "WHERE attrelid = (SELECT oid FROM pg_class "
            "WHERE relname = 'documents_tenant')"
        ).rows == (("tenant", 1),)
        assert engine.execute(
            "SELECT indkey FROM pg_index "
            "WHERE indexrelid = (SELECT oid FROM pg_class "
            "WHERE relname = 'documents_tenant')"
        ).rows == (("3",),)
        assert engine.execute(
            "SELECT indexrelid, indisprimary FROM pg_index "
            "WHERE indrelid = (SELECT oid FROM pg_class WHERE relname = 'documents') "
            "ORDER BY indexrelid"
        ).rows[0][1] is True
        assert engine.execute(
            "ALTER TABLE documents ADD COLUMN note TEXT"
        ).tag == "ALTER TABLE"
        assert engine.execute(
            "SELECT id, note FROM documents ORDER BY id LIMIT 1"
        ).rows == (("a", None),)
        assert engine.execute("TRUNCATE TABLE documents").tag == "TRUNCATE TABLE"
        assert engine.execute("SELECT count(*) FROM documents").rows == ((0,),)
        assert engine.execute("DROP TABLE documents").tag == "DROP TABLE"
    finally:
        db.close()


def test_mysql_upsert_replace_ignore_and_ddl(tmp_path):
    path = tmp_path / "mysql.npz"
    db = _open(path)
    _seed(db)
    engine = _engine(db, "mysql")
    try:
        assert engine.execute(
            "INSERT INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', 11) "
            "ON DUPLICATE KEY UPDATE price = VALUES(price)"
        ).tag == "INSERT 0 1"
        assert engine.execute(
            "SELECT price FROM documents WHERE id = 'a'"
        ).rows == ((11,),)
        assert engine.execute(
            "REPLACE INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('b', '[0,1,0,0]', 't1', 'beta', 22)"
        ).tag == "INSERT 0 1"
        assert engine.execute(
            "SELECT price FROM documents WHERE id = 'b'"
        ).rows == ((22,),)
        assert engine.execute(
            "INSERT IGNORE INTO documents (id, embedding, tenant, title, price) "
            "VALUES ('a', '[1,0,0,0]', 't1', 'alpha', 99)"
        ).tag == "INSERT 0 0"
        assert engine.execute(
            "CREATE TABLE documents (id VARCHAR(64) PRIMARY KEY, "
            "embedding VECTOR(4), tenant VARCHAR(64), price INT) "
            "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        ).tag == "CREATE TABLE"
        assert engine.execute(
            "CREATE INDEX documents_tenant ON documents (tenant) USING BTREE"
        ).tag == "CREATE INDEX"
        assert engine.execute("TRUNCATE TABLE documents").tag == "TRUNCATE TABLE"
        assert engine.execute("SELECT count(*) FROM documents").rows == ((0,),)
        assert engine.execute("DROP TABLE documents").tag == "DROP TABLE"
    finally:
        db.close()


def test_mysql_auto_increment(tmp_path):
    db = _open(tmp_path / "mysql-auto.npz")
    engine = _engine(db, "mysql")
    try:
        assert engine.execute(
            "CREATE TABLE documents (id INT AUTO_INCREMENT PRIMARY KEY, "
            "embedding VECTOR(4), title VARCHAR(64)) "
            "ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        ).tag == "CREATE TABLE"
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[1,0,0,0]', 'a')"
        )
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[0,1,0,0]', 'b')"
        )
        assert engine.execute(
            "SELECT id, title FROM documents ORDER BY id"
        ).rows == ((1, "a"), (2, "b"))
    finally:
        db.close()


def test_sqlite_completion_json_window_and_pragmas(tmp_path):
    db = _open(tmp_path / "sqlite.npz")
    _seed(db)
    engine = _engine(db, "sqlite")
    try:
        assert engine.execute(
            "SELECT id, doc -> '$.a' AS a, doc ->> '$.b[0]' AS b "
            "FROM documents ORDER BY id"
        ).rows == (("a", 1, 2), ("b", 2, 4), ("c", 3, None))
        assert engine.execute(
            "SELECT json_extract(doc, '$.a') AS a, json_type(doc, '$.b') AS t, "
            "json_valid(doc) AS v FROM documents ORDER BY id"
        ).rows == ((1, "array", True), (2, "array", True), (3, "null", True))
        assert engine.execute(
            "SELECT id, row_number() OVER (ORDER BY price) AS rn, "
            "rank() OVER (ORDER BY tenant) AS rnk FROM documents ORDER BY id"
        ).rows == (("a", 1, 1), ("b", 2, 1), ("c", 3, 3))
        assert engine.execute("PRAGMA foreign_keys").rows == ((0,),)
        assert engine.execute("PRAGMA journal_mode").rows == (("memory",),)
        assert engine.execute("PRAGMA table_xinfo(documents)").rows[0][1] == "id"
    finally:
        db.close()


def test_sqlite_completion_ddl_autoincrement_and_savepoints(tmp_path):
    path = tmp_path / "sqlite-ddl.npz"
    db = _open(path)
    engine = _engine(db, "sqlite")
    try:
        assert engine.execute(
            "CREATE TABLE documents (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "embedding BLOB, title TEXT)"
        ).tag == "CREATE TABLE"
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[1,0,0,0]', 'a')"
        )
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[0,1,0,0]', 'b')"
        )
        assert engine.execute(
            "SELECT id, title FROM documents ORDER BY id"
        ).rows == ((1, "a"), (2, "b"))
        assert engine.execute(
            "CREATE INDEX documents_title ON documents (title)"
        ).tag == "CREATE INDEX"
        assert engine.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index' ORDER BY name"
        ).rows == (("documents_pkey",), ("documents_title",))
        assert engine.execute(
            "ALTER TABLE documents ADD COLUMN note TEXT"
        ).tag == "ALTER TABLE"
        assert engine.execute(
            "SELECT id, note FROM documents ORDER BY id LIMIT 1"
        ).rows == ((1, None),)
        assert engine.execute("BEGIN").tag == "BEGIN"
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[0,0,1,0]', 'c')"
        )
        engine.execute("SAVEPOINT s1")
        engine.execute(
            "INSERT INTO documents (embedding, title) VALUES ('[0,0,0,1]', 'd')"
        )
        engine.execute("ROLLBACK TO SAVEPOINT s1")
        engine.execute("COMMIT")
        assert engine.execute(
            "SELECT title FROM documents ORDER BY id"
        ).rows == (("a",), ("b",), ("c",))
    finally:
        db.close()


def test_completion_rejects_cross_dialect_grammar(tmp_path):
    db = _open(tmp_path / "gates.npz")
    _seed(db)
    try:
        with pytest.raises(SQLSyntaxError):
            _engine(db, "mysql").execute(
                "SELECT id FROM documents WHERE title ILIKE 'A%'"
            )
        with pytest.raises(SQLSyntaxError):
            _engine(db, "sqlite").execute(
                "SELECT DISTINCT ON (tenant) tenant FROM documents"
            )
        with pytest.raises(SQLSyntaxError):
            _engine(db, "postgres").execute(
                "INSERT INTO documents (id, embedding) VALUES ('x', '[1,0,0,0]') "
                "ON DUPLICATE KEY UPDATE title = 'x'"
            )
        with pytest.raises(SQLSyntaxError):
            _engine(db, "sqlite").execute("TRUNCATE TABLE documents")
        with pytest.raises(SQLSyntaxError):
            _engine(db, "postgres").execute(
                "CREATE TABLE t (id TEXT PRIMARY KEY, embedding VECTOR(4)) WITHOUT ROWID"
            )
        with pytest.raises(SQLSyntaxError):
            _engine(db, "postgres").execute(
                "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "embedding VECTOR(4))"
            )
    finally:
        db.close()


def test_completion_ddl_rejects_invalid_combinations(tmp_path):
    db = _open(tmp_path / "ddl-gates.npz")
    _seed(db)
    try:
        engine = _engine(db, "sqlite")
        with pytest.raises(SQLError) as error:
            engine.execute(
                "CREATE TABLE other (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "embedding BLOB) WITHOUT ROWID"
            )
        assert error.value.code == "0A000"
        engine.execute(
            "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding BLOB)"
        )
        with pytest.raises(SQLError) as error:
            engine.execute("CREATE INDEX documents_pkey ON documents (id)")
        assert error.value.code == "42P07"
    finally:
        db.close()


def test_completion_ddl_is_write_gated(tmp_path):
    path = tmp_path / "readonly.npz"
    db = _open(path)
    _seed(db)
    db.close()
    readonly = _open(path, readonly=True)
    try:
        with pytest.raises(SQLError) as error:
            _engine(readonly, "postgres").execute(
                "CREATE TABLE documents (id TEXT PRIMARY KEY, embedding VECTOR(4))"
            )
        assert error.value.code == "25006"
    finally:
        readonly.close()

    writable = _open(path)
    try:
        engine = _engine(writable, "postgres")
        engine.execute("BEGIN")
        with pytest.raises(SQLError) as error:
            engine.execute("TRUNCATE TABLE documents")
        assert error.value.code == "0A000"
        engine.execute("ROLLBACK")
    finally:
        writable.close()
