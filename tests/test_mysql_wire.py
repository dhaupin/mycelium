"""Raw protocol tests for the MySQL wire server."""

from __future__ import annotations

import asyncio
import json
import struct

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.sql.mysql_wire_server import (
    CLIENT_CONNECT_WITH_DB,
    CLIENT_LONG_PASSWORD,
    CLIENT_MULTI_RESULTS,
    CLIENT_MULTI_STATEMENTS,
    CLIENT_PLUGIN_AUTH,
    CLIENT_PROTOCOL_41,
    CLIENT_SECURE_CONNECTION,
    CLIENT_SSL,
    CLIENT_TRANSACTIONS,
    COM_FIELD_LIST,
    COM_PING,
    COM_QUERY,
    COM_STMT_CLOSE,
    COM_STMT_EXECUTE,
    COM_STMT_PREPARE,
    MySqlServer,
)

CLIENT_CAPABILITIES = (
    CLIENT_LONG_PASSWORD
    | CLIENT_CONNECT_WITH_DB
    | CLIENT_PROTOCOL_41
    | CLIENT_TRANSACTIONS
    | CLIENT_SECURE_CONNECTION
    | CLIENT_MULTI_STATEMENTS
    | CLIENT_MULTI_RESULTS
    | CLIENT_PLUGIN_AUTH
)


async def read_packet(reader):
    header = await reader.readexactly(4)
    length = int.from_bytes(header[:3], "little")
    sequence = header[3]
    return sequence, await reader.readexactly(length)


def write_packet(writer, payload, sequence):
    writer.write(len(payload).to_bytes(3, "little") + bytes([sequence]) + payload)


async def startup(reader, writer, client_capabilities=CLIENT_CAPABILITIES):
    sequence, handshake = await read_packet(reader)
    assert sequence == 0
    assert handshake[0] == 10
    offset = handshake.index(b"\x00", 1) + 1
    offset += 4 + 8 + 1
    server_capabilities = struct.unpack_from("<H", handshake, offset)[0]
    server_capabilities |= struct.unpack_from("<H", handshake, offset + 5)[0] << 16
    assert server_capabilities & CLIENT_PROTOCOL_41
    payload = (
        struct.pack("<I", client_capabilities)
        + struct.pack("<I", 0)
        + bytes([0x21])
        + b"\x00" * 23
        + b"test\x00"
        + b"\x00"
        + b"mycelium\x00"
        + b"mysql_native_password\x00"
    )
    write_packet(writer, payload, 1)
    await writer.drain()
    sequence, ok = await read_packet(reader)
    assert sequence == 2
    assert ok[0] == 0
    return handshake


def _read_lenenc(payload, offset):
    first = payload[offset]
    offset += 1
    if first < 0xFB:
        return first, offset
    if first == 0xFC:
        return struct.unpack_from("<H", payload, offset)[0], offset + 2
    if first == 0xFD:
        return int.from_bytes(payload[offset : offset + 3], "little"), offset + 3
    if first == 0xFE:
        return struct.unpack_from("<Q", payload, offset)[0], offset + 8
    raise AssertionError(f"unexpected length-encoded prefix {first}")


def _read_lenenc_str(payload, offset):
    length, offset = _read_lenenc(payload, offset)
    return payload[offset : offset + length], offset + length


def _column_name(payload):
    offset = 0
    for _ in range(4):
        _, offset = _read_lenenc_str(payload, offset)
    name, offset = _read_lenenc_str(payload, offset)
    return name.decode("utf-8")


def _row(payload):
    offset = 0
    values = []
    while offset < len(payload):
        if payload[offset] == 0xFB:
            values.append(None)
            offset += 1
        else:
            value, offset = _read_lenenc_str(payload, offset)
            values.append(value.decode("utf-8"))
    return tuple(values)


async def read_result(reader):
    sequence, first = await read_packet(reader)
    if first[0] == 0xFF:
        code = struct.unpack_from("<H", first, 1)[0]
        sqlstate = first[4:9].decode("ascii") if first[3:4] == b"#" else ""
        return {"error": (code, sqlstate, first[9:].decode("utf-8"))}
    if first[0] == 0x00:
        return {"ok": first}
    count, _ = _read_lenenc(first, 0)
    columns = []
    for _ in range(count):
        _, definition = await read_packet(reader)
        columns.append(_column_name(definition))
    _, eof = await read_packet(reader)
    assert eof[0] == 0xFE
    rows = []
    while True:
        _, packet = await read_packet(reader)
        if packet[0] == 0xFE and len(packet) < 9:
            break
        rows.append(_row(packet))
    return {"columns": columns, "rows": rows, "eof": eof}


async def query(reader, writer, sql):
    write_packet(writer, bytes([COM_QUERY]) + sql.encode("utf-8"), 0)
    await writer.drain()
    return await read_result(reader)


async def field_list(reader, writer, table, pattern="%"):
    payload = (
        bytes([COM_FIELD_LIST])
        + table.encode("utf-8")
        + b"\x00"
        + pattern.encode("utf-8")
        + b"\x00"
    )
    write_packet(writer, payload, 0)
    await writer.drain()
    names = []
    while True:
        _, packet = await read_packet(reader)
        if packet[0] == 0xFE and len(packet) < 9:
            return names
        names.append(_column_name(packet))


async def prepare(reader, writer, sql):
    write_packet(writer, bytes([COM_STMT_PREPARE]) + sql.encode("utf-8"), 0)
    await writer.drain()
    _, packet = await read_packet(reader)
    assert packet[0] == 0
    statement_id = struct.unpack_from("<I", packet, 1)[0]
    num_columns = struct.unpack_from("<H", packet, 5)[0]
    num_params = struct.unpack_from("<H", packet, 7)[0]
    param_names = []
    for _ in range(num_params):
        _, definition = await read_packet(reader)
        param_names.append(_column_name(definition))
    if num_params:
        _, eof = await read_packet(reader)
        assert eof[0] == 0xFE
    columns = []
    for _ in range(num_columns):
        _, definition = await read_packet(reader)
        columns.append(_column_name(definition))
    if num_columns:
        _, eof = await read_packet(reader)
        assert eof[0] == 0xFE
    return statement_id, num_params, columns, param_names


async def send_execute(writer, statement_id, params):
    null_bitmap = bytearray((len(params) + 7) // 8)
    types = b""
    values = b""
    for index, value in enumerate(params):
        if value is None:
            null_bitmap[index // 8] |= 1 << (index % 8)
            types += bytes([0x06, 0x00])
        elif isinstance(value, int):
            types += bytes([0x08, 0x00])
            values += struct.pack("<q", value)
        else:
            raw = str(value).encode("utf-8")
            types += bytes([0xFE, 0x00])
            values += bytes([len(raw)]) + raw
    payload = (
        bytes([COM_STMT_EXECUTE])
        + struct.pack("<I", statement_id)
        + b"\x00"
        + struct.pack("<I", 1)
        + bytes(null_bitmap)
        + b"\x01"
        + types
        + values
    )
    write_packet(writer, payload, 0)
    await writer.drain()


async def read_binary_result(reader, string_columns):
    _, first = await read_packet(reader)
    if first[0] == 0xFF:
        return {"error": (struct.unpack_from("<H", first, 1)[0], first[9:].decode("utf-8"))}
    count, _ = _read_lenenc(first, 0)
    columns = []
    for _ in range(count):
        _, definition = await read_packet(reader)
        columns.append(_column_name(definition))
    _, eof = await read_packet(reader)
    assert eof[0] == 0xFE
    rows = []
    while True:
        _, packet = await read_packet(reader)
        if packet[0] == 0xFE and len(packet) < 9:
            break
        offset = 1
        null_bitmap = packet[offset : offset + (count + 7) // 8]
        offset += (count + 7) // 8
        values = []
        for index in range(count):
            if null_bitmap[index // 8] & (1 << (index % 8)):
                values.append(None)
            elif index in string_columns:
                value, offset = _read_lenenc_str(packet, offset)
                values.append(value.decode("utf-8"))
            else:
                raise AssertionError("test only decodes string columns")
        rows.append(tuple(values))
    return {"columns": columns, "rows": rows}


async def scenario(tmp_path):
    db = MyceliumDB.open(
        tmp_path / "mysql-wire.npz",
        dim=4,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
    )
    db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha", "price": 10})
    db.put("b", [0, 1, 0, 0], {"tenant": "t1", "title": "beta", "price": 20})
    db.put("c", [0, 0, 1, 0], {"tenant": "t2", "title": "gamma", "price": 30})
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    try:
        await startup(reader, writer)

        result = await query(reader, writer, "SELECT VERSION()")
        assert result["columns"] == ["version"]
        assert result["rows"] == [("8.0.36-mycelium",)]

        result = await query(
            reader,
            writer,
            "SELECT `id`, `title` FROM `documents` "
            "WHERE `tenant` = 't1' ORDER BY `price` DESC",
        )
        assert result["columns"] == ["id", "title"]
        assert result["rows"] == [("b", "beta"), ("a", "alpha")]

        result = await query(
            reader,
            writer,
            "SELECT GROUP_CONCAT(title ORDER BY price DESC SEPARATOR '|') "
            "AS titles FROM documents",
        )
        assert result["rows"] == [("gamma|beta|alpha",)]

        result = await query(
            reader,
            writer,
            "SELECT GROUP_CONCAT(title, ':', price ORDER BY price DESC) "
            "AS entries FROM documents",
        )
        assert result["rows"] == [("gamma:30,beta:20,alpha:10",)]

        result = await query(
            reader, writer, "SELECT id FROM documents ORDER BY id LIMIT 1, 2"
        )
        assert result["rows"] == [("b",), ("c",)]

        result = await query(reader, writer, "SHOW TABLES")
        assert result["rows"] == [("documents",)]

        result = await query(
            reader, writer, "SHOW VARIABLES LIKE 'version%'"
        )
        assert result["columns"] == ["Variable_name", "Value"]
        assert result["rows"] == [
            ("version", "8.0.36-mycelium"),
            ("version_comment", "MyceliumDB MySQL-compatible wire"),
        ]

        result = await query(reader, writer, "SHOW COLUMNS FROM documents")
        assert result["columns"] == [
            "Field",
            "Type",
            "Null",
            "Key",
            "Default",
            "Extra",
        ]
        assert result["rows"][0] == ("id", "text", "NO", "PRI", None, "")
        assert result["rows"][1] == ("embedding", "vector", "NO", "", None, "")

        result = await query(
            reader,
            writer,
            "SELECT @@version_comment, @@sql_mode, DATABASE(), USER()",
        )
        assert result["rows"][0][0] == "MyceliumDB MySQL-compatible wire"
        assert result["rows"][0][2:] == ("mycelium", "mycelium@localhost")

        result = await query(
            reader, writer, "SELECT * FROM information_schema.schemata"
        )
        assert result["columns"] == [
            "catalog_name",
            "schema_name",
            "default_character_set_name",
            "default_collation_name",
            "sql_path",
        ]
        assert result["rows"] == [
            ("def", "mycelium", "utf8mb4", "utf8mb4_general_ci", None)
        ]

        assert await field_list(reader, writer, "documents") == [
            "id",
            "embedding",
            "tenant",
            "title",
            "price",
        ]
        assert await field_list(reader, writer, "documents", "t%") == [
            "tenant",
            "title",
        ]

        statement_id, num_params, columns, param_names = await prepare(
            reader,
            writer,
            "SELECT id, title FROM documents WHERE tenant = ? ORDER BY price DESC",
        )
        assert num_params == 1
        assert columns == ["id", "title"]
        assert param_names == ["?"]
        await send_execute(writer, statement_id, ["t1"])
        result = await read_binary_result(reader, {0, 1})
        assert result["columns"] == ["id", "title"]
        assert result["rows"] == [("b", "beta"), ("a", "alpha")]

        write_packet(
            writer,
            bytes([COM_STMT_CLOSE]) + struct.pack("<I", statement_id),
            0,
        )
        await writer.drain()
        await send_execute(writer, statement_id, ["t1"])
        result = await read_binary_result(reader, set())
        assert result["error"][0] == 1235

        result = await query(
            reader,
            writer,
            "INSERT INTO documents (id, embedding, title) "
            "VALUES ('d', '[0,0,0,1]', 'delta')",
        )
        assert result["ok"][0] == 0

        result = await query(
            reader, writer, "UPDATE documents SET title = 'delta2' WHERE id = 'd'"
        )
        assert result["ok"][0] == 0

        result = await query(
            reader, writer, "SELECT id, title FROM documents WHERE id = 'd'"
        )
        assert result["rows"] == [("d", "delta2")]

        result = await query(reader, writer, "DELETE FROM documents WHERE id = 'd'")
        assert result["ok"][0] == 0

        result = await query(reader, writer, "SELECT missing FROM documents")
        assert result["error"][0] == 1054
        assert result["error"][1] == "42703"

        result = await query(
            reader, writer, "INSERT INTO documents (id, embedding) "
            "VALUES ('d', '[0,0,0,1]') RETURNING id"
        )
        assert result["error"][0] == 1064

        ssl_reader, ssl_writer = await asyncio.open_connection(
            "127.0.0.1", server.port
        )
        try:
            await read_packet(ssl_reader)
            ssl_payload = (
                struct.pack("<I", CLIENT_SSL | CLIENT_PROTOCOL_41)
                + struct.pack("<I", 0)
                + bytes([0x21])
                + b"\x00" * 23
            )
            write_packet(ssl_writer, ssl_payload, 1)
            await ssl_writer.drain()
            _, error = await read_packet(ssl_reader)
            assert error[0] == 0xFF
            assert error[4:9] == b"08S01"
        finally:
            ssl_writer.close()
            await ssl_writer.wait_closed()

        plain_reader, plain_writer = await asyncio.open_connection(
            "127.0.0.1", server.port
        )
        try:
            await startup(
                plain_reader,
                plain_writer,
                CLIENT_CAPABILITIES & ~CLIENT_MULTI_STATEMENTS,
            )
            result = await query(plain_reader, plain_writer, "SELECT 1; SELECT 2")
            assert result["error"][0] == 1064
        finally:
            plain_writer.close()
            await plain_writer.wait_closed()

        write_packet(writer, bytes([COM_PING]), 0)
        await writer.drain()
        sequence, ok = await read_packet(reader)
        assert sequence == 1
        assert ok[0] == 0
    finally:
        writer.close()
        await writer.wait_closed()
        await server.close()
        db.close()


def test_mysql_wire_scenario(tmp_path):
    asyncio.run(scenario(tmp_path))


def test_mysql_wire_receipt(tmp_path):
    from experiments.mysql_wire_receipt import main

    out = tmp_path / "receipt.json"
    assert main(["--out", str(out)]) == 0
    receipt = json.loads(out.read_text(encoding="utf-8"))
    assert receipt["format"] == "mycelium-mysql-wire@1"
    assert receipt["cases"] == {"total": 9, "passed": 9, "failed": 0}
