"""MySQL Connector/Python certification for prepared statements and metadata."""

from __future__ import annotations

import asyncio

import pytest

mysql = pytest.importorskip("mysql.connector")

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
    db = _open_db(tmp_path / "mysql-connector.npz")
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()

    def client():
        connection = mysql.connect(
            host="127.0.0.1",
            port=server.port,
            user="mycelium",
            password="",
            database="mycelium",
            autocommit=True,
            use_pure=True,
            ssl_disabled=True,
        )
        try:
            cursor = connection.cursor(prepared=True)
            cursor.execute("SELECT 1")
            assert list(cursor.fetchone()) == [1]
            cursor.execute(
                "SELECT id, title, price FROM documents "
                "WHERE tenant = %s ORDER BY price DESC",
                ("t1",),
            )
            assert [column[0] for column in cursor.description] == [
                "id",
                "title",
                "price",
            ]
            assert [list(row) for row in cursor.fetchall()] == [
                ["b", "beta", 20],
                ["a", "alpha", 10],
            ]
            cursor.execute(
                "SELECT id, title, price FROM documents "
                "WHERE tenant = %s ORDER BY price DESC",
                ("t2",),
            )
            assert [list(row) for row in cursor.fetchall()] == [
                ["c", "gamma", 30],
            ]

            cursor.execute(
                "INSERT INTO documents (id, embedding, title, price) "
                "VALUES (%s, %s, %s, %s)",
                ("d", "[0,0,0,1]", "delta", 40),
            )
            cursor.execute(
                "UPDATE documents SET title = %s, price = %s WHERE id = %s",
                ("delta2", 41, "d"),
            )
            cursor.execute(
                "SELECT id, title, price FROM documents WHERE id = %s", ("d",)
            )
            assert [list(row) for row in cursor.fetchall()] == [["d", "delta2", 41]]
            cursor.execute("DELETE FROM documents WHERE id = %s", ("d",))
            cursor.close()

            cursor = connection.cursor()
            cursor.execute("SHOW VARIABLES LIKE 'version%'")
            assert [list(row) for row in cursor.fetchall()] == [
                ["version", "8.0.36-mycelium"],
                ["version_comment", "MyceliumDB MySQL-compatible wire"],
            ]
            cursor.execute("SHOW COLUMNS FROM documents")
            assert cursor.fetchall()[0] == ("id", "text", "NO", "PRI", None, "")
            cursor.execute(
                "SELECT @@version_comment, DATABASE(), USER(), "
                "COUNT(*) FROM information_schema.schemata"
            )
            assert cursor.fetchone() == (
                "MyceliumDB MySQL-compatible wire",
                "mycelium",
                "mycelium@localhost",
                1,
            )
        finally:
            connection.close()

    try:
        await asyncio.to_thread(client)
    finally:
        await server.close()
        db.close()


def test_mysql_connector_prepared(tmp_path):
    asyncio.run(_scenario(tmp_path))


def test_mysql_prepared_receipt(tmp_path):
    import json

    from experiments.mysql_prepared_receipt import main

    out = tmp_path / "prepared.json"
    assert main(["--out", str(out)]) == 0
    receipt = json.loads(out.read_text(encoding="utf-8"))
    assert receipt["format"] == "mycelium-mysql-prepared@1"
    assert receipt["cases"] == {"total": 6, "passed": 6, "failed": 0}
