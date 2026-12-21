"""CREATE TABLE persists an empty declared schema; a reopen can insert."""

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine


def _open(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "ddl.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    catalog = Catalog.from_store(
        db,
        table="records",
        key="id",
        vector=None,
        schema_path=tmp_path / "schema.json",
    )
    return db, Engine(db, catalog, dialect="sqlite")


def test_create_table_persists_and_reopens(tmp_path):
    db, engine = _open(tmp_path)
    try:
        engine.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, n INTEGER)")
        assert list(engine.execute("SELECT id FROM notes").rows) == []
        engine.execute("INSERT INTO notes (id, n) VALUES (?, ?)", ["a", 3])
        assert list(engine.execute("SELECT id, n FROM notes").rows) == [("a", 3)]
        db.flush()
    finally:
        db.close()

    db, engine = _open(tmp_path)
    try:
        assert list(engine.execute("SELECT id FROM notes").rows) == [("a",)]
        engine.execute("INSERT INTO notes (id, n) VALUES (?, ?)", ["b", 4])
        assert sorted(engine.execute("SELECT id FROM notes").rows) == [("a",), ("b",)]
    finally:
        db.close()
