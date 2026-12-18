"""Raw protocol tests for the PostgreSQL wire server."""

from __future__ import annotations

import asyncio
import struct

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.pgwire_server import MAX_MESSAGE_BYTES, PgServer


async def read_message(reader):
    kind = await reader.readexactly(1)
    length = struct.unpack("!i", await reader.readexactly(4))[0]
    return kind, await reader.readexactly(length - 4)


async def startup(reader, writer, ssl=False):
    if ssl:
        writer.write(struct.pack("!ii", 8, 80877103))
        await writer.drain()
        assert await reader.readexactly(1) == b"N"
    payload = (
        struct.pack("!i", 196608)
        + b"user\x00test\x00database\x00test\x00client_encoding\x00UTF8\x00\x00"
    )
    writer.write(struct.pack("!i", len(payload) + 4) + payload)
    await writer.drain()
    messages = []
    while True:
        kind, body = await read_message(reader)
        messages.append((kind, body))
        if kind == b"Z":
            return messages


def data_row(body: bytes) -> tuple:
    count = struct.unpack("!h", body[:2])[0]
    offset = 2
    values = []
    for _ in range(count):
        length = struct.unpack("!i", body[offset : offset + 4])[0]
        offset += 4
        if length < 0:
            values.append(None)
        else:
            values.append(body[offset : offset + length].decode("utf-8"))
            offset += length
    return tuple(values)


async def scenario(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "wire.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    engine = Engine(db, Catalog.from_store(db))
    server = await PgServer(engine, "127.0.0.1", 0).start()
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    try:
        messages = await startup(reader, writer, ssl=True)
        assert messages[0][0] == b"R"
        assert messages[-1] == (b"Z", b"I")

        query = b"SELECT id, title FROM documents WHERE tenant = 't1' ORDER BY price DESC\x00"
        writer.write(b"Q" + struct.pack("!i", len(query) + 4) + query)
        await writer.drain()
        rows = []
        while True:
            kind, body = await read_message(reader)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert rows == [("b", "beta"), ("a", "alpha")]

        query = b"SELECT string_agg(title, '|' ORDER BY price DESC) FROM documents\x00"
        writer.write(b"Q" + struct.pack("!i", len(query) + 4) + query)
        await writer.drain()
        rows = []
        while True:
            kind, body = await read_message(reader)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert rows == [("gamma|beta|alpha",)]

        statement = "SELECT id, title FROM documents WHERE tenant = $1 ORDER BY price DESC\x00".encode()
        parse = b"\x00" + statement + struct.pack("!h", 1) + struct.pack("!i", 0)
        writer.write(b"P" + struct.pack("!i", len(parse) + 4) + parse)
        bind = (
            b"\x00\x00"
            + struct.pack("!h", 0)
            + struct.pack("!h", 1)
            + struct.pack("!i", 2)
            + b"t1"
            + struct.pack("!h", 0)
        )
        writer.write(b"B" + struct.pack("!i", len(bind) + 4) + bind)
        describe = b"P\x00"
        writer.write(b"D" + struct.pack("!i", len(describe) + 4) + describe)
        execute = b"\x00" + struct.pack("!i", 1)
        writer.write(b"E" + struct.pack("!i", len(execute) + 4) + execute)
        writer.write(b"S" + struct.pack("!i", 4))
        await writer.drain()

        kinds = []
        rows = []
        while True:
            kind, body = await read_message(reader)
            kinds.append(kind)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert kinds[:3] == [b"1", b"2", b"T"]
        assert b"s" in kinds
        assert rows == [("b", "beta")]

        execute = b"\x00" + struct.pack("!i", 0)
        writer.write(b"E" + struct.pack("!i", len(execute) + 4) + execute)
        writer.write(b"S" + struct.pack("!i", 4))
        await writer.drain()
        kinds = []
        rows = []
        while True:
            kind, body = await read_message(reader)
            kinds.append(kind)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert b"C" in kinds
        assert rows == [("a", "alpha")]

        aggregate_query = b"SELECT count(*) FROM documents\x00"
        writer.write(
            b"Q" + struct.pack("!i", len(aggregate_query) + 4) + aggregate_query
        )
        await writer.drain()
        kinds = []
        rows = []
        while True:
            kind, body = await read_message(reader)
            kinds.append(kind)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert b"C" in kinds
        assert rows == [("3",)]

        insert = (
            b"INSERT INTO documents (id, embedding, tenant, title, price) "
            b"VALUES ('d', '{0,0,0,1}', 't2', 'delta', 40)\x00"
        )
        writer.write(b"Q" + struct.pack("!i", len(insert) + 4) + insert)
        await writer.drain()
        kinds = []
        tags = []
        while True:
            kind, body = await read_message(reader)
            kinds.append(kind)
            if kind == b"C":
                tags.append(body.rstrip(b"\x00"))
            if kind == b"Z":
                break
        assert tags == [b"INSERT 0 1"]

        select = b"SELECT id, title FROM documents WHERE id = 'd'\x00"
        writer.write(b"Q" + struct.pack("!i", len(select) + 4) + select)
        await writer.drain()
        rows = []
        while True:
            kind, body = await read_message(reader)
            if kind == b"D":
                rows.append(data_row(body))
            if kind == b"Z":
                break
        assert rows == [("d", "delta")]

        update = b"UPDATE documents SET price = 45 WHERE id = 'd'\x00"
        writer.write(b"Q" + struct.pack("!i", len(update) + 4) + update)
        await writer.drain()
        tags = []
        while True:
            kind, body = await read_message(reader)
            if kind == b"C":
                tags.append(body.rstrip(b"\x00"))
            if kind == b"Z":
                break
        assert tags == [b"UPDATE 1"]

        delete = b"DELETE FROM documents WHERE id = 'd'\x00"
        writer.write(b"Q" + struct.pack("!i", len(delete) + 4) + delete)
        await writer.drain()
        tags = []
        while True:
            kind, body = await read_message(reader)
            if kind == b"C":
                tags.append(body.rstrip(b"\x00"))
            if kind == b"Z":
                break
        assert tags == [b"DELETE 1"]

        join_rows, join_tags, join_errors, _ = await simple_query(
            reader,
            writer,
            "SELECT a.id, b.id FROM documents a "
            "JOIN documents b ON a.id = b.id ORDER BY a.id",
        )
        assert join_tags == [b"SELECT 3"]
        assert join_errors == []
        assert join_rows == [("a", "a"), ("b", "b"), ("c", "c")]
    finally:
        writer.close()
        await writer.wait_closed()
        await server.close()
        db.close()


def test_pgwire_startup_simple_extended_and_error(tmp_path):
    asyncio.run(scenario(tmp_path))


async def malformed_frames(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "malformed.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"title": "alpha"})
    server = await PgServer(Engine(db, Catalog.from_store(db)), "127.0.0.1", 0).start()
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
        try:
            await startup(reader, writer)
            for length in (0, 3, MAX_MESSAGE_BYTES + 1):
                writer.write(b"Q" + struct.pack("!i", length))
                await writer.drain()
                kind, body = await read_message(reader)
                assert kind == b"E"
                assert b"08P01" in body
                assert await reader.read() == b""
                writer.close()
                await writer.wait_closed()
                reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
                await startup(reader, writer)

            statement = "SELECT id FROM documents\x00".encode()
            parse = b"\x00" + statement + struct.pack("!h", 0)
            writer.write(b"P" + struct.pack("!i", len(parse) + 4) + parse)
            await writer.drain()
            assert (await read_message(reader))[0] == b"1"

            bind = b"\x00\x00\x00"
            writer.write(b"B" + struct.pack("!i", len(bind) + 4) + bind)
            await writer.drain()
            kinds = []
            while True:
                kind, body = await read_message(reader)
                kinds.append((kind, body))
                if kind == b"Z":
                    break
            assert kinds[0][0] == b"E"
            assert b"truncated frontend message" in kinds[0][1]
        finally:
            writer.close()
            await writer.wait_closed()
    finally:
        await server.close()
        db.close()


def test_pgwire_malformed_frames_fail_closed(tmp_path):
    asyncio.run(malformed_frames(tmp_path))


async def simple_query(reader, writer, sql):
    payload = sql.encode("utf-8") + b"\x00"
    writer.write(b"Q" + struct.pack("!i", len(payload) + 4) + payload)
    await writer.drain()
    rows = []
    tags = []
    errors = []
    status = None
    while True:
        kind, body = await read_message(reader)
        if kind == b"D":
            rows.append(data_row(body))
        elif kind == b"C":
            tags.append(body.rstrip(b"\x00"))
        elif kind == b"E":
            errors.append(body)
        elif kind == b"Z":
            status = body.decode("ascii")
            break
    return rows, tags, errors, status


async def transaction_scenario(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "tx.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"title": "alpha"})
    server = await PgServer(Engine(db, Catalog.from_store(db)), "127.0.0.1", 0).start()
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    try:
        await startup(reader, writer)
        _, tags, _, status = await simple_query(reader, writer, "BEGIN")
        assert tags == [b"BEGIN"]
        assert status == "T"

        insert = (
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('b', '{0,1,0,0}', 'beta')"
        )
        _, tags, _, status = await simple_query(reader, writer, insert)
        assert tags == [b"INSERT 0 1"]
        assert status == "T"
        rows, _, _, status = await simple_query(
            reader, writer, "SELECT id FROM documents ORDER BY id"
        )
        assert rows == [("a",), ("b",)]
        assert status == "T"

        _, _, errors, status = await simple_query(reader, writer, insert)
        assert errors and b"23505" in errors[0]
        assert status == "E"
        _, _, errors, status = await simple_query(
            reader, writer, "SELECT id FROM documents"
        )
        assert errors and b"25P02" in errors[0]
        assert status == "E"
        _, tags, _, status = await simple_query(reader, writer, "ROLLBACK")
        assert tags == [b"ROLLBACK"]
        assert status == "I"
        rows, _, _, status = await simple_query(
            reader, writer, "SELECT id FROM documents ORDER BY id"
        )
        assert rows == [("a",)]
        assert status == "I"

        _, tags, _, status = await simple_query(
            reader, writer, "START TRANSACTION"
        )
        assert tags == [b"BEGIN"]
        assert status == "T"
        _, tags, _, status = await simple_query(reader, writer, "COMMIT")
        assert tags == [b"COMMIT"]
        assert status == "I"
    finally:
        writer.close()
        await writer.wait_closed()
        await server.close()
        db.close()


def test_pgwire_transactions_and_abort_status(tmp_path):
    asyncio.run(transaction_scenario(tmp_path))
