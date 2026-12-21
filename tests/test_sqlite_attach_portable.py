"""ATTACH DATABASE opens a portable artifact as a read-only schema."""

import hashlib

import pytest

import mycelium.collection
import mycelium.db
from mycelium import MyceliumDB
from mycelium.portable import PORTABLE_MAGICS, looks_portable
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.errors import SQLError
from mycelium_ext.adapters.sql.executor import Engine


def _vector(number):
    return [float(number), 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]


def _write_store(path, keys):
    db = MyceliumDB.open(path, dim=8)
    try:
        for number, key in enumerate(keys):
            db.put(key, _vector(number), {"tag": key, "n": number})
    finally:
        db.close()


@pytest.fixture()
def session(tmp_path):
    main_path = tmp_path / "main.npz"
    other = tmp_path / "other.npz"
    _write_store(main_path, ["a1", "a2"])
    _write_store(other, ["b1", "b2"])
    portable = tmp_path / "other.mycs"
    mycs4 = tmp_path / "other.mycs4"
    db = MyceliumDB.open(other)
    try:
        db.export_portable(portable)
        db.export_portable(mycs4, format="mycs4")
    finally:
        db.close()
    database = MyceliumDB.open(main_path)
    engine = Engine(database, Catalog.from_store(database), dialect="sqlite")
    try:
        yield engine, portable, mycs4
    finally:
        database.close()


def test_a_portable_artifact_attaches_read_only(session):
    engine, portable, _ = session
    assert engine.execute(f"ATTACH DATABASE '{portable}' AS o").tag == "ATTACH"
    assert engine.execute("SELECT id, n FROM o.documents ORDER BY n").rows == (
        ("b1", 0),
        ("b2", 1),
    )
    assert engine.execute(
        "SELECT m.id, o.id FROM documents m JOIN o.documents o ON m.n = o.n "
        "ORDER BY m.id"
    ).rows == (("a1", "b1"), ("a2", "b2"))
    assert [row[0] for row in engine.execute(
        "SELECT name FROM o.sqlite_master WHERE type = 'table'"
    ).rows] == ["documents"]
    assert [row[1] for row in engine.execute("PRAGMA database_list").rows] == [
        "main",
        "o",
    ]


def test_the_attached_schema_refuses_writes_and_leaves_the_artifact_alone(session):
    engine, portable, _ = session
    before = hashlib.sha256(portable.read_bytes()).hexdigest()
    engine.execute(f"ATTACH DATABASE '{portable}' AS o")
    with pytest.raises(SQLError) as refused:
        engine.execute("INSERT INTO o.documents (id, n, embedding) VALUES ('z', 9, '[0,1,0,0,0,0,0,0]')")
    assert refused.value.code == "0A000"
    assert "read-only" in str(refused.value)
    with pytest.raises(SQLError) as refused_update:
        engine.execute("UPDATE o.documents SET n = 5")
    assert refused_update.value.code == "0A000"
    with pytest.raises(SQLError) as refused_delete:
        engine.execute("DELETE FROM o.documents")
    assert refused_delete.value.code == "0A000"
    assert hashlib.sha256(portable.read_bytes()).hexdigest() == before


def test_the_main_schema_stays_writable(session):
    engine, portable, _ = session
    engine.execute(f"ATTACH DATABASE '{portable}' AS o")
    assert engine.execute(
        "INSERT INTO documents (id, n, embedding) VALUES ('a3', 3, '[3,1,0,0,0,0,0,0]')"
    ).tag.startswith("INSERT")
    assert engine.execute("SELECT count(*) FROM documents").rows == ((3,),)
    assert engine.execute("SELECT count(*) FROM o.documents").rows == ((2,),)


def test_detach_closes_the_attached_schema(session):
    engine, portable, _ = session
    engine.execute(f"ATTACH DATABASE '{portable}' AS o")
    assert engine.execute("DETACH DATABASE o").tag == "DETACH"
    with pytest.raises(SQLError) as missing:
        engine.execute("SELECT id FROM o.documents")
    assert missing.value.code in ("1", "42P01")


def test_a_mycs4_artifact_attaches_too(session):
    engine, _, mycs4 = session
    engine.execute(f"ATTACH DATABASE '{mycs4}' AS o4")
    assert engine.execute("SELECT id FROM o4.documents ORDER BY id").rows == (
        ("b1",),
        ("b2",),
    )


def test_a_broken_artifact_fails_closed(session, tmp_path):
    engine, _, _ = session
    broken = tmp_path / "broken.mycs"
    broken.write_bytes(b"MYCS3\n" + b"\x00" * 16)
    with pytest.raises(SQLError) as refused:
        engine.execute(f"ATTACH DATABASE '{broken}' AS bad")
    assert refused.value.code == "58030"


def test_the_primary_database_is_still_refused(session):
    engine, _, _ = session
    with pytest.raises(SQLError) as refused:
        engine.execute(f"ATTACH DATABASE '{engine.db.path}' AS again")
    assert refused.value.code == "1"


def test_one_magic_tuple_is_shared():
    assert mycelium.db._PORTABLE_MAGICS is PORTABLE_MAGICS
    assert mycelium.collection._PORTABLE_MAGICS is PORTABLE_MAGICS
    assert looks_portable("/definitely/not/here") is False
    assert PORTABLE_MAGICS == (b"MYCS1\n", b"MYCS2\n", b"MYCS3\n", b"MYCS4\n")
