import asyncio

import pytest

pg8000 = pytest.importorskip("pg8000")
from pg8000.dbapi import DatabaseError, connect

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.pgwire_server import PgServer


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
    db = _open_db(tmp_path / "pg8000.npz")
    server = await PgServer(
        Engine(db, Catalog.from_store(db)), "127.0.0.1", 0
    ).start()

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
            assert [column[0] for column in cursor.description] == ["id", "title"]
            assert [list(row) for row in cursor.fetchall()] == [
                ["a", "alpha"],
                ["b", "beta"],
                ["c", "gamma"],
            ]

            cursor.execute("SHOW server_version")
            assert [list(row) for row in cursor.fetchall()] == [["16.0"]]

            cursor.execute(
                "SELECT relname, relkind FROM pg_catalog.pg_class ORDER BY relname"
            )
            assert [list(row) for row in cursor.fetchall()] == [
                ["documents", "r"],
                ["documents_pkey", "i"],
            ]
            cursor.execute("SELECT count(*) AS n FROM pg_catalog.pg_attribute")
            assert [list(row) for row in cursor.fetchall()] == [[6]]
            cursor.execute("SELECT indexname FROM pg_catalog.pg_indexes")
            assert [list(row) for row in cursor.fetchall()] == [["documents_pkey"]]

            connection.commit()
            connection.autocommit = True
            cursor.execute("BEGIN")
            cursor.execute(
                "INSERT INTO documents (id, embedding, title) "
                "VALUES ('d', '[0,0,0,1]', 'delta')"
            )
            cursor.execute("SAVEPOINT before_delete")
            cursor.execute("DELETE FROM documents WHERE id = 'a'")
            cursor.execute("ROLLBACK TO SAVEPOINT before_delete")
            cursor.execute("SELECT id FROM documents ORDER BY id")
            assert [list(row) for row in cursor.fetchall()] == [
                ["a"], ["b"], ["c"], ["d"]
            ]
            cursor.execute("COMMIT")
            cursor.execute("SELECT id FROM documents ORDER BY id")
            assert [list(row) for row in cursor.fetchall()] == [
                ["a"], ["b"], ["c"], ["d"]
            ]

            cursor.execute(
                "INSERT INTO documents (id, embedding, title) "
                "VALUES ('e', '[0,0,1,0]', 'epsilon') RETURNING id, title"
            )
            assert [column[0] for column in cursor.description] == ["id", "title"]
            assert [list(row) for row in cursor.fetchall()] == [["e", "epsilon"]]

            cursor.execute(
                "UPDATE documents SET title = 'epsilon2' WHERE id = 'e' "
                "RETURNING id, title"
            )
            assert [list(row) for row in cursor.fetchall()] == [["e", "epsilon2"]]

            cursor.execute("DELETE FROM documents WHERE id = 'e' RETURNING id")
            assert [list(row) for row in cursor.fetchall()] == [["e"]]

            cursor.execute("BEGIN")
            with pytest.raises(DatabaseError) as duplicate:
                cursor.execute(
                    "INSERT INTO documents (id, embedding) VALUES ('a', '[1,0,0,0]')"
                )
            assert duplicate.value.args[0]["C"] == "23505"
            with pytest.raises(DatabaseError) as aborted:
                cursor.execute("SELECT id FROM documents")
            assert aborted.value.args[0]["C"] == "25P02"
            cursor.execute("ROLLBACK")
            cursor.execute("SELECT count(*) AS n FROM documents")
            assert [list(row) for row in cursor.fetchall()] == [[4]]

            cursor.execute(
                "SELECT id, vector_distance(embedding, '[1,0,0,0]', 'cosine') "
                "AS distance FROM documents ORDER BY distance LIMIT 2"
            )
            assert [list(row) for row in cursor.fetchall()] == [["a", 0.0], ["b", 1.0]]
        finally:
            connection.close()

    try:
        await asyncio.to_thread(client)
    finally:
        await server.close()
        db.close()


def test_pg8000_client_queries_and_transactions(tmp_path):
    asyncio.run(_scenario(tmp_path))
