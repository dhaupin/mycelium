"""Audit round 1: HTTP framing, read-only concurrency, and MySQL binary rows."""

from __future__ import annotations

import json
import socket
import struct
import threading
import time
import urllib.error
import urllib.request

import pytest

from mycelium import MyceliumDB
from mycelium_ext.adapters.sql.catalog import Catalog
from mycelium_ext.adapters.sql.executor import Engine
from mycelium_ext.connectors.http_api_server import HttpApiServer
from mycelium_ext.connectors.sql.mysql_wire_server import (
    COM_PING,
    COM_STMT_EXECUTE,
    COM_STMT_PREPARE,
    MySqlServer,
    _packet,
)


def _make_http_db(tmp_path, *, readonly=False, count=0):
    path = tmp_path / "audit-http.npz"
    if not path.exists():
        db = MyceliumDB.open(
            path, dim=4, log=False, fsync=False, auto_flush=False, compact=False
        )
        if count:
            db.put_many(
                [f"k{index:03d}" for index in range(count)],
                [[1, 0, 0, 0]] * count,
                [{"g": index % 7, "n": index} for index in range(count)],
            )
            db.build_payload_index()
        else:
            db.put("a", [1, 0, 0, 0], {"n": 0})
        db.close()
    return MyceliumDB.open(path, readonly=readonly)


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


def _http_query(port, sql, params=None):
    body = {"sql": sql}
    if params is not None:
        body["params"] = params
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/query",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _http_d1(port, sql, params=None):
    body = {"sql": sql, "params": params or []}
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/query",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def _track_engine(engine, delay=0.02):
    """Wrap execute() to count overlapping calls and widen the race window."""
    real_execute = engine.execute
    guard = threading.Lock()
    state = {"active": 0, "peak": 0}

    def tracked(*args, **kwargs):
        with guard:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            time.sleep(delay)
            return real_execute(*args, **kwargs)
        finally:
            with guard:
                state["active"] -= 1

    engine.execute = tracked
    return state


@pytest.mark.parametrize("authorized", [True, False])
def test_huge_content_length_is_rejected_without_a_handler_crash(tmp_path, authorized):
    db = _make_http_db(tmp_path)
    api = HttpApiServer(db, token="secret").start()
    handler_errors = []
    api.server.handle_error = lambda request, address: handler_errors.append(address)
    try:
        headers = (
            b"POST /v1/query HTTP/1.1\r\nHost: x\r\n"
            + (b"Authorization: Bearer secret\r\n" if authorized else b"")
            + b"Content-Length: "
            + b"9" * 5000
            + b"\r\n\r\nx"
        )
        reply = _raw_http(api, headers)
        expected = b"400 Bad Request" if authorized else b"401 Unauthorized"
        assert reply.split(b"\r\n", 1)[0].endswith(expected)
        assert handler_errors == []
        request = urllib.request.Request(
            f"http://127.0.0.1:{api.port}/health",
            headers={"Authorization": "Bearer secret"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            assert response.status == 200
    finally:
        api.stop()
        db.close()


def test_transfer_encoding_identity_cannot_smuggle_a_second_request(tmp_path):
    db = _make_http_db(tmp_path)
    api = HttpApiServer(db, token="secret").start()
    try:
        smuggled = b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n"
        request = (
            b"POST /v1/query HTTP/1.1\r\nHost: x\r\n"
            b"Authorization: Bearer secret\r\n"
            b"Transfer-Encoding: identity\r\n\r\n" + smuggled
        )
        reply = _raw_http(api, request)
        assert reply.count(b"HTTP/1.1 ") == 1
        assert reply.split(b"\r\n", 1)[0].endswith(b"400 Bad Request")
        assert b"Connection: close" in reply
        assert b"mycelium-http" not in reply
    finally:
        api.stop()
        db.close()


def test_readonly_http_sql_requests_are_serialized_and_stay_correct(tmp_path):
    db = _make_http_db(tmp_path, readonly=True, count=150)
    api = HttpApiServer(db).start()
    assert api.concurrent_reads is True
    state = _track_engine(api.engine, delay=0.03)
    failures = []
    barrier = threading.Barrier(2)
    try:
        def worker(group):
            sql = (
                "SELECT id, (SELECT count(*) FROM documents e "
                "WHERE e.n <= documents.n) AS c FROM documents "
                f"WHERE g = {group} ORDER BY id"
            )
            barrier.wait()
            for _ in range(3):
                status, body = _http_query(api.port, sql)
                if status != 200:
                    failures.append((status, body))
                    continue
                for key, value in body["rows"]:
                    if value != int(key[1:]) + 1:
                        failures.append((key, value))
        threads = [threading.Thread(target=worker, args=(group,)) for group in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert failures == []
        assert state["peak"] == 1
    finally:
        api.stop()
        db.close()


def test_readonly_d1_requests_use_the_shared_engine_lock(tmp_path):
    db = _make_http_db(tmp_path, readonly=True, count=150)
    api = HttpApiServer(db).start()
    assert api.d1_engine is not api.engine
    state = _track_engine(api.d1_engine, delay=0.03)
    failures = []
    barrier = threading.Barrier(2)
    sql = (
        "SELECT id, (SELECT count(*) FROM documents e "
        "WHERE e.n <= documents.n) AS c FROM documents "
        "WHERE g = ? ORDER BY id"
    )
    try:
        def worker(group):
            barrier.wait()
            for _ in range(3):
                status, body = _http_d1(api.port, sql, [group])
                if status != 200:
                    failures.append((status, body))
                    continue
                for row in body["result"][0]["results"]:
                    if row["c"] != int(row["id"][1:]) + 1:
                        failures.append(row)
        threads = [threading.Thread(target=worker, args=(group,)) for group in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert failures == []
        assert state["peak"] == 1
    finally:
        api.stop()
        db.close()


def _read_mysql_packet(sock):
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


def _mysql_connect(port):
    sock = socket.create_connection(("127.0.0.1", port), timeout=5)
    sequence, _handshake = _read_mysql_packet(sock)
    capabilities = 0x00000200 | 0x00000004 | 0x00040000 | 0x00080000
    response = (
        struct.pack("<IIB", capabilities, 16 * 1024 * 1024, 0x21)
        + b"\x00" * 23
        + b"u\x00"
        + b"\x00"
        + b"mysql_native_password\x00"
    )
    sock.sendall(_packet(response, sequence + 1))
    sequence, ok = _read_mysql_packet(sock)
    assert ok[0] == 0
    return sock


def _mysql_prepare(sock, sql):
    sock.sendall(_packet(bytes([COM_STMT_PREPARE]) + sql.encode("utf-8"), 0))
    sequence, response = _read_mysql_packet(sock)
    assert response[0] == 0, response
    statement_id = struct.unpack_from("<I", response, 1)[0]
    had_columns = struct.unpack_from("<H", response, 5)[0]
    num_params = struct.unpack_from("<H", response, 7)[0]
    for _ in range(num_params):
        _read_mysql_packet(sock)
    if num_params:
        _read_mysql_packet(sock)
    for _ in range(had_columns):
        _read_mysql_packet(sock)
    if had_columns:
        _read_mysql_packet(sock)
    return statement_id


def _lenenc(value: bytes) -> bytes:
    return bytes([len(value)]) + value


def _mysql_execute(sock, statement_id, params=b""):
    payload = (
        bytes([COM_STMT_EXECUTE])
        + struct.pack("<I", statement_id)
        + b"\x00"
        + struct.pack("<I", 1)
        + params
    )
    sock.sendall(_packet(payload, 0))
    sequence, first = _read_mysql_packet(sock)
    if first[0] in (0x00, 0xFF):
        return first[0], first, []
    count, _ = first[0], None
    for _ in range(count):
        _read_mysql_packet(sock)
    _read_mysql_packet(sock)
    rows = []
    while True:
        _sequence, packet = _read_mysql_packet(sock)
        if packet[0] == 0xFE and len(packet) < 9:
            break
        rows.append(packet)
    return None, first, rows


async def _mysql_server(tmp_path, payload):
    path = tmp_path / "audit-mysql.npz"
    db = MyceliumDB.open(
        path, dim=4, log=False, fsync=False, auto_flush=False, compact=False
    )
    db.put("a", [1, 0, 0, 0], payload)
    server = await MySqlServer(
        Engine(db, Catalog.from_store(db), dialect="mysql"), "127.0.0.1", 0
    ).start()
    return db, server


def test_mysql_binary_rows_use_the_reserved_null_bitmap_bits(tmp_path):
    import asyncio

    async def scenario():
        db, server = await _mysql_server(
            tmp_path, {"tenant": "t1", "title": None, "price": 10}
        )
        try:
            def client():
                sock = _mysql_connect(server.port)
                try:
                    statement = _mysql_prepare(sock, "SELECT NULL AS a, 1 AS b")
                    _kind, _first, rows = _mysql_execute(sock, statement)
                    assert rows == [b"\x00\x04" + struct.pack("<q", 1)]

                    statement = _mysql_prepare(
                        sock,
                        "SELECT 1 AS a, 2 AS b, 3 AS c, 4 AS d, 5 AS e, 6 AS f, "
                        "NULL AS g",
                    )
                    _kind, _first, rows = _mysql_execute(sock, statement)
                    assert rows == [
                        b"\x00\x00\x01" + b"".join(struct.pack("<q", i) for i in range(1, 7))
                    ]

                    statement = _mysql_prepare(
                        sock,
                        "SELECT id, title, price FROM documents WHERE tenant = ?",
                    )
                    params = b"\x00" + b"\x01" + bytes([0xFE, 0x00]) + _lenenc(b"t1")
                    _kind, _first, rows = _mysql_execute(sock, statement, params)
                    # 3 columns: title (index 1) is NULL, so bit 3 is set.
                    assert rows == [
                        b"\x00\x08" + _lenenc(b"a") + struct.pack("<q", 10)
                    ]
                finally:
                    sock.close()
            await asyncio.to_thread(client)
        finally:
            await server.close()
            db.close()

    asyncio.run(scenario())


def test_mysql_binary_out_of_range_integer_returns_error_and_keeps_connection(tmp_path):
    import asyncio

    async def scenario():
        db, server = await _mysql_server(tmp_path, {"n": 1})
        try:
            def client():
                sock = _mysql_connect(server.port)
                try:
                    statement = _mysql_prepare(
                        sock, "SELECT 9223372036854775807 + 1 AS v"
                    )
                    kind, first, _rows = _mysql_execute(sock, statement)
                    assert kind == 0xFF
                    assert struct.unpack_from("<H", first, 1)[0] == 1105
                    assert first[3:4] == b"#"
                    assert first[4:9] == b"22003"
                    assert b"out of range" in first[9:]
                    sock.sendall(_packet(bytes([COM_PING]), 0))
                    _sequence, ok = _read_mysql_packet(sock)
                    assert ok[0] == 0
                finally:
                    sock.close()
            await asyncio.to_thread(client)
        finally:
            await server.close()
            db.close()

    asyncio.run(scenario())
