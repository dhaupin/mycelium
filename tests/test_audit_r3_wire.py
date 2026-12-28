"""Audit round 3: HTTP Transfer-Encoding scope and MySQL wire protocol edges."""

from __future__ import annotations

import asyncio
import socket
import struct

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api_server import HttpApiServer
from mycelium_ext.connectors.sql.mysql_wire_server import (
    CLIENT_PLUGIN_AUTH,
    CLIENT_PROTOCOL_41,
    CLIENT_SECURE_CONNECTION,
    CLIENT_SSL,
    COM_PING,
    COM_QUERY,
    COM_RESET_CONNECTION,
    COM_STMT_EXECUTE,
    COM_STMT_PREPARE,
    MySqlServer,
)


def _make_http_db(tmp_path):
    path = tmp_path / "audit-r3-http.npz"
    db = MyceliumDB.open(
        path, dim=4, log=False, fsync=False, auto_flush=False, compact=False
    )
    db.put("a", [1, 0, 0, 0], {"n": 0})
    return db


def _raw_http(api, request: bytes) -> bytes:
    with socket.create_connection((api.host, api.port), timeout=5) as sock:
        sock.sendall(request)
        sock.settimeout(5)
        chunks = []
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    return b"".join(chunks)


@pytest.mark.parametrize("encoding", ("identity", "chunked"))
def test_transfer_encoding_is_rejected_on_bodyless_routes(tmp_path, encoding):
    db = _make_http_db(tmp_path)
    api = HttpApiServer(db, token="secret").start()
    handler_errors = []
    api.server.handle_error = lambda request, address: handler_errors.append(address)
    try:
        smuggled = b"GET /v1/tables HTTP/1.1\r\nHost: x\r\n\r\n"
        body = smuggled if encoding == "identity" else b"0\r\n\r\n" + smuggled
        request = (
            b"GET /health HTTP/1.1\r\nHost: x\r\n"
            b"Authorization: Bearer secret\r\n"
            b"Transfer-Encoding: "
            + encoding.encode("ascii")
            + b"\r\n\r\n"
            + body
        )
        reply = _raw_http(api, request)
        assert reply.count(b"HTTP/1.1 ") == 1
        assert reply.split(b"\r\n", 1)[0].endswith(b"400 Bad Request")
        assert b"Connection: close" in reply
        assert b"mycelium-http" not in reply
        assert handler_errors == []
    finally:
        api.stop()
        db.close()


def _packet(payload: bytes, sequence: int) -> bytes:
    return (
        len(payload).to_bytes(3, "little")
        + bytes([sequence & 0xFF])
        + payload
    )


def _read_packet(sock) -> tuple[int, bytes]:
    header = b""
    while len(header) < 4:
        chunk = sock.recv(4 - len(header))
        if not chunk:
            raise EOFError("closed")
        header += chunk
    length = int.from_bytes(header[:3], "little")
    body = b""
    while len(body) < length:
        chunk = sock.recv(length - len(body))
        if not chunk:
            raise EOFError("closed mid packet")
        body += chunk
    return header[3], body


def _connect(port: int):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    sock.settimeout(5)
    sequence, _handshake = _read_packet(sock)
    capabilities = (
        CLIENT_PROTOCOL_41
        | 0x00000004
        | CLIENT_SECURE_CONNECTION
        | 0x00040000
        | CLIENT_PLUGIN_AUTH
    )
    response = (
        struct.pack("<IIB", capabilities, 16 * 1024 * 1024, 0x21)
        + b"\x00" * 23
        + b"u\x00"
        + b"\x00"
        + b"mysql_native_password\x00"
    )
    sock.sendall(_packet(response, sequence + 1))
    sequence, ok = _read_packet(sock)
    assert ok[0] == 0
    return sock


def _prepare(sock, sql: str) -> int:
    sock.sendall(_packet(bytes([COM_STMT_PREPARE]) + sql.encode("utf-8"), 0))
    _sequence, response = _read_packet(sock)
    assert response[0] == 0, response
    statement_id = struct.unpack_from("<I", response, 1)[0]
    had_columns = struct.unpack_from("<H", response, 5)[0]
    num_params = struct.unpack_from("<H", response, 7)[0]
    for _ in range(num_params):
        _read_packet(sock)
    if num_params:
        _read_packet(sock)
    for _ in range(had_columns):
        _read_packet(sock)
    if had_columns:
        _read_packet(sock)
    return statement_id


def _execute_binary(sock, statement_id: int, param_block: bytes):
    payload = (
        bytes([COM_STMT_EXECUTE])
        + struct.pack("<I", statement_id)
        + b"\x00"
        + struct.pack("<I", 1)
        + param_block
    )
    sock.sendall(_packet(payload, 0))
    _sequence, first = _read_packet(sock)
    if first[0] in (0x00, 0xFF):
        return first, []
    count = first[0]
    for _ in range(count):
        _read_packet(sock)
    _read_packet(sock)
    rows = []
    while True:
        _sequence, packet = _read_packet(sock)
        if packet[0] == 0xFE and len(packet) < 9:
            break
        rows.append(packet)
    return first, rows


def _query(sock, sql: str):
    sock.sendall(_packet(bytes([COM_QUERY]) + sql.encode("utf-8"), 0))
    _sequence, first = _read_packet(sock)
    if first[0] in (0x00, 0xFF):
        return first, []
    count = first[0]
    for _ in range(count):
        _read_packet(sock)
    _read_packet(sock)
    rows = []
    while True:
        _sequence, packet = _read_packet(sock)
        if packet[0] == 0xFE and len(packet) < 9:
            break
        rows.append(packet)
    return first, rows


def _run_mysql_client(tmp_path, client):
    async def scenario():
        path = tmp_path / "audit-r3-mysql.npz"
        db = MyceliumDB.open(
            path, dim=4, log=False, fsync=False, auto_flush=False, compact=False
        )
        db.put("a", [1, 0, 0, 0], {"n": 1})
        server = await MySqlServer(
            Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
        ).start()
        try:
            await asyncio.to_thread(client, server.port)
            await asyncio.sleep(0.05)
        finally:
            await server.close()
            db.close()

    asyncio.run(scenario())


def test_mysql_unsigned_integer_parameters_decode_as_unsigned(tmp_path):
    def client(port):
        sock = _connect(port)
        try:
            statement = _prepare(
                sock, "SELECT ? AS a, ? AS b, ? AS c, ? AS d"
            )
            types = bytes(
                [0x01, 0x80, 0x02, 0x80, 0x03, 0x80, 0x09, 0x80]
            )
            values = (
                struct.pack("<B", 255)
                + struct.pack("<H", 65535)
                + struct.pack("<I", 0xFFFFFFFF)
                + b"\xff\xff\xff"
            )
            first, rows = _execute_binary(
                sock, statement, b"\x00" + b"\x01" + types + values
            )
            assert first[0] == 0x04
            expected = (
                b"\x00\x00"
                + struct.pack("<q", 255)
                + struct.pack("<q", 65535)
                + struct.pack("<q", 0xFFFFFFFF)
                + struct.pack("<q", 0xFFFFFF)
            )
            assert rows == [expected]
        finally:
            sock.close()

    _run_mysql_client(tmp_path, client)


def test_mysql_client_ssl_flag_is_rejected_even_with_extra_handshake_bytes(tmp_path):
    def client(port):
        sock = socket.create_connection(("127.0.0.1", port), timeout=5)
        sock.settimeout(5)
        try:
            sequence, _handshake = _read_packet(sock)
            capabilities = (
                CLIENT_SSL
                | CLIENT_PROTOCOL_41
                | CLIENT_SECURE_CONNECTION
                | CLIENT_PLUGIN_AUTH
            )
            payload = (
                struct.pack("<IIB", capabilities, 16 * 1024 * 1024, 0x21)
                + b"\x00" * 23
                + b"u\x00"
                + b"\x00"
                + b"mysql_native_password\x00"
            )
            sock.sendall(_packet(payload, sequence + 1))
            _sequence, response = _read_packet(sock)
            assert response[0] == 0xFF
            assert response[4:9] == b"08S01"
        finally:
            sock.close()

    _run_mysql_client(tmp_path, client)


def test_mysql_reset_connection_drops_temporary_tables(tmp_path):
    def client(port):
        sock = _connect(port)
        try:
            first, _ = _query(
                sock, "CREATE TEMPORARY TABLE t_keep (id TEXT PRIMARY KEY)"
            )
            assert first[0] == 0, first
            first, _ = _query(sock, "INSERT INTO t_keep (id) VALUES ('a')")
            assert first[0] == 0, first
            first, rows = _query(sock, "SELECT id FROM t_keep")
            assert first[0] == 1
            assert rows == [b"\x01a"]

            sock.sendall(_packet(bytes([COM_RESET_CONNECTION]), 0))
            _sequence, ok = _read_packet(sock)
            assert ok[0] == 0

            first, _rows = _query(sock, "SELECT id FROM t_keep")
            assert first[0] == 0xFF
            sock.sendall(_packet(bytes([COM_PING]), 0))
            _sequence, ok = _read_packet(sock)
            assert ok[0] == 0
        finally:
            sock.close()

    _run_mysql_client(tmp_path, client)
