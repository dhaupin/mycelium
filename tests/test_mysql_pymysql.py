"""Real-client certification for the MySQL wire door."""

from __future__ import annotations

import asyncio

import pytest

pymysql = pytest.importorskip("pymysql")
from pymysql.err import MySQLError

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.mysql_wire_server import MySqlServer


def _open_db(path):
    db = MyceliumDB.open(
        path,
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    return db


async def _scenario(tmp_path):
    db = _open_db(tmp_path / "pymysql.npz")
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()

    def client():
        connection = pymysql.connect(
            host="127.0.0.1",
            port=server.port,
            user="mycelium",
            password="",
            database="mycelium",
            autocommit=True,
            client_flag=pymysql.constants.CLIENT.MULTI_STATEMENTS,
        )
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT VERSION()")
            assert cursor.fetchone()[0] == "8.0.36-mycelium"

            cursor.execute(
                "SELECT `id`, `title` FROM `documents` "
                "WHERE `tenant` = %s ORDER BY `price` DESC",
                ("t1",),
            )
            assert [column[0] for column in cursor.description] == ["id", "title"]
            assert [list(row) for row in cursor.fetchall()] == [
                ["b", "beta"],
                ["a", "alpha"],
            ]

            cursor.execute("SHOW TABLES")
            assert [list(row) for row in cursor.fetchall()] == [["documents"]]

            cursor.execute("SELECT 1; SELECT 2")
            assert cursor.fetchone()[0] == 1
            assert cursor.nextset() is True
            assert cursor.fetchone()[0] == 2

            cursor.execute(
                "INSERT INTO documents (id, embedding, title) "
                "VALUES (%s, %s, %s)",
                ("d", "[0,0,0,1]", "delta"),
            )
            cursor.execute(
                "UPDATE documents SET title = %s WHERE id = %s",
                ("delta2", "d"),
            )
            cursor.execute("SELECT id, title FROM documents WHERE id = %s", ("d",))
            assert [list(row) for row in cursor.fetchall()] == [["d", "delta2"]]
            cursor.execute("DELETE FROM documents WHERE id = %s", ("d",))

            with pytest.raises(MySQLError) as error:
                cursor.execute("SELECT missing FROM documents")
            assert error.value.args[0] == 1054

            connection.ping()
        finally:
            connection.close()

    try:
        await asyncio.to_thread(client)
    finally:
        await server.close()
        db.close()


def test_pymysql_client(tmp_path):
    asyncio.run(_scenario(tmp_path))
