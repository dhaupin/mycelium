"""SQ11: ATTACH DATABASE over read-only Mycelium snapshots."""

from __future__ import annotations

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog, View
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.adapters.sql.parser import AttachStatement, DetachStatement, parse


def make_db(path, rows):
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    for key, payload in rows:
        db.put(key, [1, 0, 0, 0], payload)
    db.close()


@pytest.fixture()
def attached(tmp_path):
    main = tmp_path / "main.npz"
    other = tmp_path / "other.npz"
    make_db(main, [("a", {"title": "alpha"}), ("b", {"title": "beta"})])
    make_db(other, [("a", {"name": "attached-a"}), ("b", {"name": "attached-b"})])
    db = MyceliumDB.open(main, dim=4)
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        yield engine, main, other
    finally:
        engine.catalog.close_attached()
        db.close()


def attach(engine, path, schema="other"):
    return engine.execute("ATTACH DATABASE ? AS " + schema, [str(path)])


def test_attach_queries_and_metadata(attached):
    engine, _, other = attached
    result = attach(engine, other)
    assert result.tag == "ATTACH"

    result = engine.execute("SELECT id, name FROM other.documents ORDER BY id")
    assert result.rows == (("a", "attached-a"), ("b", "attached-b"))

    result = engine.execute("PRAGMA database_list")
    assert result.rows[0][1:] == ("main", str(engine._base_db.path))
    assert result.rows[1] == (1, "other", str(other))

    result = engine.execute(
        "SELECT type, name FROM other.sqlite_master ORDER BY type, name"
    )
    assert ("table", "documents") in result.rows
    assert ("index", "documents_pkey") in result.rows

    result = engine.execute("PRAGMA table_info(other.documents)")
    assert [row[1] for row in result.rows] == ["id", "embedding", "name"]


def test_attach_joins_with_main_and_detaches(attached):
    engine, _, other = attached
    attach(engine, other)
    result = engine.execute(
        "SELECT d.id, d.title, o.name FROM documents d "
        "JOIN other.documents o ON d.id = o.id ORDER BY d.id"
    )
    assert result.rows == (
        ("a", "alpha", "attached-a"),
        ("b", "beta", "attached-b"),
    )

    assert engine.execute("DETACH DATABASE other").tag == "DETACH"
    assert engine.catalog.attached == {}
    with pytest.raises(SQLError) as error:
        engine.execute("SELECT * FROM other.documents")
    assert error.value.code == "42P01"

    writable = MyceliumDB.open(other, dim=4)
    writable.close()


def test_attach_writes_dml_and_ddl(attached):
    engine, _, other = attached
    attach(engine, other)
    engine.execute(
        "INSERT INTO other.documents (id, embedding, name) "
        "VALUES ('c', '[0,0,1,0]', 'attached-c')"
    )
    engine.execute("UPDATE other.documents SET name = 'changed' WHERE id = 'a'")
    engine.execute("DELETE FROM other.documents WHERE id = 'b'")
    engine.execute("CREATE TABLE other.extra (id TEXT PRIMARY KEY, embedding BLOB)")
    engine.execute("ALTER TABLE other.documents ADD COLUMN extra TEXT")
    engine.execute("CREATE INDEX other.idx ON other.documents (name)")
    assert engine.execute(
        "SELECT id, name, extra FROM other.documents ORDER BY id"
    ).rows == (("a", "changed", None), ("c", "attached-c", None))
    assert engine.execute("SELECT id FROM other.extra").rows == ()

    for statement in (
        "CREATE VIEW other.view AS SELECT id FROM other.documents",
        "CREATE TRIGGER other.trig AFTER INSERT ON other.documents BEGIN "
        "SELECT 1; END",
    ):
        with pytest.raises(SQLError) as error:
            engine.execute(statement)
        assert error.value.code == "0A000", statement

    engine.execute("DROP TABLE other.extra")
    engine.execute("DETACH DATABASE other")

    writable = MyceliumDB.open(other, dim=4)
    try:
        catalog = Catalog.from_store(writable)
        assert catalog.table("documents").has_column("extra")
        assert writable.get("a")[1]["name"] == "changed"
        assert "b" not in writable
        assert "c" in writable
    finally:
        writable.close()


@pytest.mark.parametrize("schema", ["main", "temp", "local", "public", "sqlite_x"])
def test_attach_rejects_reserved_schema_names(attached, schema):
    engine, _, other = attached
    with pytest.raises(SQLError) as error:
        attach(engine, other, schema)
    assert error.value.code == "1"


def test_attach_rejects_duplicate_primary_and_sqlite_files(attached, tmp_path):
    engine, main, other = attached
    attach(engine, other)
    with pytest.raises(SQLError) as error:
        attach(engine, other, "other")
    assert error.value.code == "1"

    with pytest.raises(SQLError) as error:
        attach(engine, main, "primary")
    assert error.value.code == "1"

    sqlite_file = tmp_path / "not-mycelium.sqlite"
    sqlite_file.write_text("SQLite format 3\x00", encoding="latin-1")
    with pytest.raises(SQLError) as error:
        attach(engine, sqlite_file, "file")
    assert error.value.code == "0A000"


def test_attach_rejects_missing_and_invalid_files(attached, tmp_path):
    engine, _, _ = attached
    with pytest.raises(SQLError) as error:
        attach(engine, tmp_path / "missing.npz", "missing")
    assert error.value.code == "58030"

    invalid = tmp_path / "invalid.npz"
    invalid.write_text("not a Mycelium snapshot")
    with pytest.raises(SQLError) as error:
        attach(engine, invalid, "invalid")
    assert error.value.code == "58030"


def test_attach_detach_errors_and_transaction(attached):
    engine, _, other = attached
    with pytest.raises(SQLError) as error:
        engine.execute("DETACH DATABASE other")
    assert error.value.code == "1"
    with pytest.raises(SQLError) as error:
        engine.execute("DETACH DATABASE main")
    assert error.value.code == "1"

    engine.execute("BEGIN")
    with pytest.raises(SQLError) as error:
        attach(engine, other)
    assert error.value.code == "0A000"
    engine.execute("ROLLBACK")

    attach(engine, other)
    engine.execute("BEGIN")
    with pytest.raises(SQLError) as error:
        engine.execute(
            "INSERT INTO other.documents (id, embedding) VALUES ('c', '[0,0,1,0]')"
        )
    assert error.value.code == "0A000"
    engine.execute("ROLLBACK")
    engine.execute("DETACH DATABASE other")

    with pytest.raises(SQLError) as error:
        engine.execute("ATTACH DATABASE ? AS other", [123])
    assert error.value.code == "22023"


def test_attach_works_on_a_read_only_primary(tmp_path):
    main = tmp_path / "main.npz"
    other = tmp_path / "other.npz"
    make_db(main, [("a", {"title": "alpha"})])
    make_db(other, [("a", {"name": "attached"})])
    db = MyceliumDB.open(main, readonly=True)
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        attach(engine, other)
        assert engine.execute("SELECT name FROM other.documents").rows == (
            ("attached",),
        )
    finally:
        engine.catalog.close_attached()
        db.close()


def test_parser_gates_attach_to_sqlite():
    assert isinstance(parse("ATTACH 'x.npz' AS x", "sqlite"), AttachStatement)
    assert isinstance(parse("DETACH DATABASE x", "sqlite"), DetachStatement)
    with pytest.raises(Exception) as error:
        parse("ATTACH 'x.npz' AS x", "postgres")
    assert "not supported" in str(error.value)


def test_attached_views_fail_closed(tmp_path):
    main = tmp_path / "main.npz"
    other = tmp_path / "other.npz"
    make_db(main, [("a", {"title": "alpha"})])
    make_db(other, [("a", {"name": "attached"})])
    other_db = MyceliumDB.open(other, dim=4, auto_flush=False, log=False, fsync=False)
    catalog = Catalog.from_store(other_db)
    try:
        catalog.add_view(View("names", "SELECT name FROM documents"))
        catalog.save_schema()
    finally:
        other_db.close()
    db = MyceliumDB.open(main, dim=4)
    engine = Engine(db, Catalog.from_store(db), dialect="sqlite")
    try:
        attach(engine, other)
        result = engine.execute(
            "SELECT type, name FROM other.sqlite_master WHERE type = 'view'"
        )
        assert result.rows == (("view", "names"),)
        with pytest.raises(SQLError) as error:
            engine.execute("SELECT * FROM other.names")
        assert error.value.code == "0A000"
    finally:
        engine.catalog.close_attached()
        db.close()
