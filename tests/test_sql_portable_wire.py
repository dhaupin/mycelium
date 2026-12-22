"""Both SQL wire doors serve a portable artifact, read-only by construction."""

from __future__ import annotations

import asyncio
import hashlib

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.mysql_wire_server import MySqlServer
from mycelium_ext.connectors.sql.pgwire_server import PgServer

ROWS = (
    ("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10}),
    ("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20}),
    ("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30}),
)


def _artifact(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "local.npz", dim=4, compact=True, log=False, fsync=False
    )
    for key, vector, payload in ROWS:
        db.put(key, vector, payload)
    db.flush()
    path = tmp_path / "portable.myc"
    db.export_portable(path)
    db.close()
    return path


def _engine(path, dialect):
    db = MyceliumDB.open_portable(path)
    assert db.readonly is True
    assert db.portable is True
    return db, Engine(db, Catalog.from_store(db), dialect=dialect)


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sidecars(tmp_path):
    """No WAL, lock, or delta is created beside a portable artifact."""
    return [
        entry.name
        for entry in tmp_path.iterdir()
        if entry.name.startswith("portable.myc") and entry.name != "portable.myc"
    ]


def test_pgwire_serves_a_portable_artifact(tmp_path):
    pytest.importorskip("pg8000")
    from pg8000.dbapi import DatabaseError, connect

    path = _artifact(tmp_path)
    before = _digest(path)

    async def scenario():
        db, engine = _engine(path, "postgres")
        server = await PgServer(engine, "127.0.0.1", 0).start()

        def client():
            connection = connect(
                user="mycelium",
                host="127.0.0.1",
                port=server.port,
                database="mycelium",
            )
            try:
                cursor = connection.cursor()
                cursor.execute("SELECT id, title FROM documents ORDER BY id")
                assert [list(row) for row in cursor.fetchall()] == [
                    ["a", "alpha"],
                    ["b", "beta"],
                    ["c", "gamma"],
                ]

                cursor.execute("SELECT count(*) FROM documents")
                assert cursor.fetchone()[0] == 3

                cursor.execute("SHOW server_version")
                assert [list(row) for row in cursor.fetchall()] == [["16.0"]]

                with pytest.raises(DatabaseError) as refused:
                    cursor.execute(
                        "INSERT INTO documents (id, embedding, title) "
                        "VALUES ('d', '[0,0,0,1]', 'delta')"
                    )
                assert refused.value.args[0]["C"] == "25006"
                connection.rollback()

                with pytest.raises(DatabaseError) as ddl:
                    cursor.execute("CREATE TABLE extra (id text PRIMARY KEY)")
                assert ddl.value.args[0]["C"] == "25006"
                connection.rollback()

                cursor.execute("SELECT count(*) FROM documents")
                assert cursor.fetchone()[0] == 3
            finally:
                connection.close()

        try:
            await asyncio.to_thread(client)
        finally:
            await server.close()
            db.close()

    asyncio.run(scenario())

    assert _digest(path) == before
    assert _sidecars(tmp_path) == []


def test_mysql_wire_serves_a_portable_artifact(tmp_path):
    pymysql = pytest.importorskip("pymysql")
    from pymysql.err import MySQLError

    path = _artifact(tmp_path)
    before = _digest(path)

    async def scenario():
        db, engine = _engine(path, "mysql")
        server = await MySqlServer(engine, "127.0.0.1", 0).start()

        def client():
            connection = pymysql.connect(
                host="127.0.0.1",
                port=server.port,
                user="mycelium",
                password="",
                database="mycelium",
                autocommit=True,
            )
            try:
                cursor = connection.cursor()
                cursor.execute(
                    "SELECT `id`, `title` FROM `documents` WHERE `tenant` = %s "
                    "ORDER BY `price` DESC",
                    ("t1",),
                )
                assert [list(row) for row in cursor.fetchall()] == [
                    ["b", "beta"],
                    ["a", "alpha"],
                ]

                cursor.execute("SHOW TABLES")
                assert [list(row) for row in cursor.fetchall()] == [["documents"]]

                with pytest.raises(MySQLError) as refused:
                    cursor.execute(
                        "INSERT INTO documents (id, embedding, title) "
                        "VALUES (%s, %s, %s)",
                        ("d", "[0,0,0,1]", "delta"),
                    )
                assert refused.value.args[0] == 1290

                with pytest.raises(MySQLError) as ddl:
                    cursor.execute("CREATE TABLE extra (id varchar(8) PRIMARY KEY)")
                assert ddl.value.args[0] == 1290

                cursor.execute("SELECT count(*) FROM documents")
                assert cursor.fetchone()[0] == 3
                connection.ping()
            finally:
                connection.close()

        try:
            await asyncio.to_thread(client)
        finally:
            await server.close()
            db.close()

    asyncio.run(scenario())

    assert _digest(path) == before
    assert _sidecars(tmp_path) == []
