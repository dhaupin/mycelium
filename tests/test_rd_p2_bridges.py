"""Regression tests for bridge, sidecar, HTTP, and wire protocols."""

from __future__ import annotations

import asyncio
import http.client
import json
import socket
import struct
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SIDECAR = ROOT / "integrations/vant/srv/mycelium-sidecar"
if str(SIDECAR) not in sys.path:
    sys.path.insert(0, str(SIDECAR))

from backends import MyceliumBackend  # noqa: E402
from server import make_server  # noqa: E402

from mycelium import MyceliumDB  # noqa: E402
from mycelium_ext.adapters.sql.catalog import Catalog  # noqa: E402
from mycelium_ext.adapters.sql.executor import Engine  # noqa: E402
from mycelium_ext.connectors.http_api import HttpApiServer  # noqa: E402
from mycelium_ext.connectors.sql.mysql_wire_server import (  # noqa: E402
    CLIENT_PLUGIN_AUTH,
    CLIENT_PLUGIN_AUTH_LENENC_CLIENT_DATA,
    CLIENT_PROTOCOL_41,
    CLIENT_SECURE_CONNECTION,
    MySqlServer,
)
from mycelium_ext.connectors.sql.pgwire_server import PgServer  # noqa: E402


def make_db(tmp_path, readonly=False):
    path = tmp_path / "wire.npz"
    if not path.exists():
        db = MyceliumDB.open(
            path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
        )
        db.put("a", [1, 0, 0, 0], {"tenant": "t1", "title": "alpha"})
        db.close()
    return MyceliumDB.open(path, readonly=readonly)


def call(api, method, path, body=None, token=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        response = urllib.request.urlopen(request, timeout=5)
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())
    return response.status, json.loads(response.read())


def raw_http(api, payload, timeout=0.6):
    with socket.create_connection((api.host, api.port), timeout=3) as sock:
        sock.sendall(payload)
        sock.settimeout(timeout)
        chunks = []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        except socket.timeout:
            pass
    return b"".join(chunks)


def _start_sidecar(tmp_path, token=None):
    backend = MyceliumBackend(tmp_path / "index.npz", dim=8)
    server = make_server(backend, "127.0.0.1", 0, token=token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return backend, server, thread


def _stop_sidecar(backend, server, thread):
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    backend.close()


def _sidecar_raw(port, payload, timeout=0.6):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
        sock.sendall(payload)
        sock.settimeout(timeout)
        chunks = []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        except socket.timeout:
            pass
    return b"".join(chunks)


def _sidecar_post(port, raw, path="/call", token=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-Mycelium-Token"] = token
    try:
        connection.request("POST", path, body=raw, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def test_sidecar_non_ascii_token_header_is_rejected_not_fatal(tmp_path):
    backend, server, thread = _start_sidecar(tmp_path, token="secret")
    try:
        response = _sidecar_raw(
            server.server_address[1],
            b"POST /put HTTP/1.1\r\nHost: x\r\n"
            b"X-Mycelium-Token: \xe9\r\nContent-Length: 2\r\n"
            b"Connection: close\r\n\r\n{}",
        )
        assert response.startswith(b"HTTP/1.1 401"), response
    finally:
        _stop_sidecar(backend, server, thread)


def test_sidecar_rejects_ambiguous_framing_and_pipelined_body(tmp_path):
    backend, server, thread = _start_sidecar(tmp_path)
    port = server.server_address[1]
    try:
        request = (
            b"POST /count HTTP/1.1\r\nHost: x\r\n"
            b"Transfer-Encoding: chunked\r\nContent-Length: 0\r\n\r\n"
            b"POST /count HTTP/1.1\r\nHost: x\r\n"
            b"Content-Length: 2\r\nConnection: close\r\n\r\n{}"
        )
        response = _sidecar_raw(port, request)
        assert response.count(b"HTTP/1.1") == 1, response
        assert b"Connection: close" in response

        duplicate = (
            b"POST /count HTTP/1.1\r\nHost: x\r\n"
            b"Content-Length: 0\r\nContent-Length: 2\r\n\r\n{}"
        )
        response = _sidecar_raw(port, duplicate)
        assert response.startswith(b"HTTP/1.1 400"), response
        assert b"Connection: close" in response

        # A body on GET must not become the next request on the connection.
        get_body = (
            b"GET /health HTTP/1.1\r\nHost: x\r\nContent-Length: 29\r\n\r\n"
            b"GET /count HTTP/1.1\r\nHost: x\r\n\r\n"
        )
        response = _sidecar_raw(port, get_body)
        assert response.count(b"HTTP/1.1") == 1, response
    finally:
        _stop_sidecar(backend, server, thread)


def test_sidecar_rejects_non_standard_json_and_nonfinite_output(tmp_path):
    backend, server, thread = _start_sidecar(tmp_path, token="secret")
    port = server.server_address[1]
    try:
        for raw in (
            b'{"function":"echo","args":{"x":NaN}}',
            b'{"function":"echo","args":{"x":Infinity}}',
            b'{"function":"echo","args":{"x":1e999}}',
        ):
            status, body = _sidecar_post(port, raw, token="secret")
            assert status == 400, (raw, status, body)
            parsed = json.loads(body)
            assert parsed["ok"] is False
            assert parsed["code"] == "invalid_json"

        status, body = _sidecar_post(
            port,
            b'{"function":"l2_topk","args":'
            b'{"query":[1e308,0],"rows":[[-1e308,0]],"k":1}}',
            token="secret",
        )
        assert status == 500, (status, body)
        parsed = json.loads(body)
        assert parsed["ok"] is False
        assert parsed["code"] == "EFI_BAD_OUTPUT"
        json.dumps(parsed, allow_nan=False)
    finally:
        _stop_sidecar(backend, server, thread)


def test_http_read_scope_cannot_run_ddl(tmp_path):
    statements = [
        "CREATE TABLE evil (id TEXT PRIMARY KEY)",
        "DROP TABLE documents",
        "ALTER TABLE documents ADD COLUMN z TEXT",
        "TRUNCATE TABLE documents",
        "CREATE INDEX ix ON documents (tenant)",
        "DROP INDEX IF EXISTS ix",
        "CREATE VIEW evil_view AS SELECT id FROM documents",
        "DROP VIEW IF EXISTS evil_view",
    ]
    for index, sql in enumerate(statements):
        case_dir = tmp_path / f"case-{index}"
        case_dir.mkdir()
        db = make_db(case_dir)
        api = HttpApiServer(db, api_keys={"reader": "read", "writer": "write"})
        api.start()
        try:
            status, body = call(
                api, "POST", "/v1/query", {"sql": sql}, token="reader"
            )
            assert status == 403, (sql, status, body)
            assert body["error"]["code"] == "42501", (sql, body)
            tables = call(api, "GET", "/v1/tables", token="reader")[1]["tables"]
            assert [table["name"] for table in tables] == ["documents"]
        finally:
            api.stop()
            db.close()


def test_http_rejects_ambiguous_framing_and_unread_bodies(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        smuggled = b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n"
        response = raw_http(
            api,
            b"POST /v1/query HTTP/1.1\r\nHost: x\r\n"
            b"Content-Length: 0\r\nContent-Length: "
            + str(len(smuggled)).encode()
            + b"\r\n\r\n"
            + smuggled,
        )
        assert response.count(b"HTTP/1.1") == 1, response
        assert b"Connection: close" in response

        body = b'{"sql":"SELECT 1"}'
        for header in (b"+" + str(len(body)).encode(), b"1_6"):
            response = raw_http(
                api,
                b"POST /v1/query HTTP/1.1\r\nHost: x\r\nContent-Length: "
                + header
                + b"\r\nConnection: close\r\n\r\n"
                + body,
            )
            assert response.startswith(b"HTTP/1.1 400"), response
            assert b"Connection: close" in response

        response = raw_http(
            api,
            b"POST /v1/query HTTP/1.1\r\nHost: x\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n0\r\n\r\n",
        )
        assert response.startswith(b"HTTP/1.1 400"), response
        assert b"Connection: close" in response

        response = raw_http(
            api,
            b"OPTIONS /health HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\n"
            b"helloGET /health HTTP/1.1\r\nHost: x\r\n\r\n",
        )
        assert response.count(b"HTTP/1.1") == 1, response
        assert b"Connection: close" in response
    finally:
        api.stop()
        db.close()


def test_http_and_d1_max_rows_cap_dml_returning(tmp_path):
    db = make_db(tmp_path)
    api = HttpApiServer(db)
    api.start()
    try:
        assert call(
            api, "POST", "/v1/query",
            {"sql": "CREATE TABLE t (id TEXT PRIMARY KEY, x INT)"},
        )[0] == 200
        values = ",".join(f"('k{i}',{i})" for i in range(120))
        assert call(
            api, "POST", "/v1/query",
            {"sql": f"INSERT INTO t (id, x) VALUES {values}"},
        )[0] == 200

        status, body = call(
            api,
            "POST",
            "/v1/query",
            {"sql": "UPDATE t SET x=x RETURNING id, x", "max_rows": 5},
        )
        assert status == 200
        assert len(body["rows"]) <= 5, len(body["rows"])

        status, body = call(
            api,
            "POST",
            "/query",
            {"sql": "UPDATE t SET x=x RETURNING id, x", "max_rows": 5},
        )
        assert status == 200
        assert len(body["result"][0]["results"]) <= 5
    finally:
        api.stop()
        db.close()


async def _read_pg_message(reader):
    kind = await asyncio.wait_for(reader.readexactly(1), 3)
    length = struct.unpack("!i", await asyncio.wait_for(reader.readexactly(4), 3))[0]
    payload = await asyncio.wait_for(reader.readexactly(length - 4), 3)
    return kind, payload


def _pg_message(kind, payload=b""):
    return kind + struct.pack("!i", len(payload) + 4) + payload


async def _pg_limits_scenario(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db))
    server = await PgServer(engine, "127.0.0.1", 0).start()
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    try:
        writer.write(struct.pack("!ii", 8, 196608))
        await writer.drain()
        while (await _read_pg_message(reader))[0] != b"Z":
            pass

        def bind_payload(portal, statement, length):
            return (
                portal.encode() + b"\x00" + statement.encode() + b"\x00"
                + struct.pack("!h", 0) + struct.pack("!h", 1)
                + struct.pack("!i", length) + struct.pack("!h", 0)
            )

        def parse_payload(name, sql="SELECT 1"):
            return name.encode() + b"\x00" + sql.encode() + b"\x00" + struct.pack("!h", 0)

        writer.write(_pg_message(b"P", parse_payload("p1")))
        await writer.drain()
        assert (await _read_pg_message(reader))[0] == b"1"

        writer.write(_pg_message(b"B", bind_payload("q1", "p1", -2)))
        await writer.drain()
        kind, payload = await _read_pg_message(reader)
        assert kind == b"E", (kind, payload)
        assert b"invalid parameter length" in payload
        writer.write(_pg_message(b"S"))
        await writer.drain()
        assert (await _read_pg_message(reader))[0] == b"Z"

        for index in range(1030):
            writer.write(_pg_message(b"P", parse_payload(f"cap{index}")))
        writer.write(_pg_message(b"S"))
        await writer.drain()
        kinds = []
        while True:
            kind, payload = await _read_pg_message(reader)
            kinds.append((kind, payload))
            if kind == b"Z":
                break
        assert any(kind == b"E" and b"54000" in payload for kind, payload in kinds), (
            len([kind for kind, _ in kinds if kind == b"1"])
        )
    finally:
        writer.close()
        await writer.wait_closed()
        await server.close()
        db.close()


def test_pgwire_rejects_negative_parameter_length_and_caps_prepared(tmp_path):
    asyncio.run(_pg_limits_scenario(tmp_path))


async def _pg_error_recovery_scenario(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db))
    server = await PgServer(engine, "127.0.0.1", 0).start()
    reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
    try:
        writer.write(struct.pack("!ii", 8, 196608))
        await writer.drain()
        while (await _read_pg_message(reader))[0] != b"Z":
            pass

        parse = b"p1\x00SELECT id FROM documents\x00" + struct.pack("!h", 0)
        bind_ok = b"q1\x00p1\x00" + struct.pack("!hhh", 0, 0, 0)
        bind_bad = b"q2\x00missing\x00" + struct.pack("!hhh", 0, 0, 0)
        execute = b"q1\x00" + struct.pack("!i", 0)
        writer.write(
            _pg_message(b"P", parse)
            + _pg_message(b"B", bind_ok)
            + _pg_message(b"B", bind_bad)
            + _pg_message(b"E", execute)
            + _pg_message(b"S")
        )
        await writer.drain()
        kinds = []
        while True:
            kind, _ = await _read_pg_message(reader)
            kinds.append(kind)
            if kind == b"Z":
                break
        assert kinds == [b"1", b"2", b"E", b"Z"], kinds

        writer.write(_pg_message(b"Q", b"\xff\x00"))
        await writer.drain()
        assert (await _read_pg_message(reader))[0] == b"E"
        assert (await _read_pg_message(reader))[0] == b"Z"

        writer.write(_pg_message(b"Q", b"SELECT count(*) FROM documents\x00"))
        await writer.drain()
        kinds = []
        while True:
            kind, _ = await _read_pg_message(reader)
            kinds.append(kind)
            if kind == b"Z":
                break
        assert b"C" in kinds and kinds[-1] == b"Z", kinds
    finally:
        writer.close()
        await writer.wait_closed()
        await server.close()
        db.close()


def test_pgwire_errors_wait_for_sync_and_keep_connection_alive(tmp_path):
    asyncio.run(_pg_error_recovery_scenario(tmp_path))


async def _mysql_auth_scenario(tmp_path):
    db = make_db(tmp_path)
    engine = Engine(db, Catalog.from_store(db), dialect="mysql")
    server = await MySqlServer(engine, "127.0.0.1", 0).start()
    try:
        async def send_handshake(capabilities, tail):
            reader, writer = await asyncio.open_connection("127.0.0.1", server.port)
            try:
                header = await asyncio.wait_for(reader.readexactly(4), 3)
                length = int.from_bytes(header[:3], "little")
                await asyncio.wait_for(reader.readexactly(length), 3)
                response = (
                    struct.pack("<IIB", capabilities, 16 * 1024 * 1024, 0x21)
                    + b"\x00" * 23
                    + b"user\x00"
                    + tail
                )
                writer.write(len(response).to_bytes(3, "little") + b"\x01" + response)
                await writer.drain()
                try:
                    header = await asyncio.wait_for(reader.readexactly(4), 2)
                    length = int.from_bytes(header[:3], "little")
                    body = await asyncio.wait_for(reader.readexactly(length), 2)
                    return "packet", body[:1]
                except (asyncio.IncompleteReadError, ConnectionResetError):
                    return "closed", b""
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except (ConnectionResetError, BrokenPipeError):
                    pass

        forged_lenenc = (
            CLIENT_PROTOCOL_41
            | CLIENT_SECURE_CONNECTION
            | CLIENT_PLUGIN_AUTH
            | CLIENT_PLUGIN_AUTH_LENENC_CLIENT_DATA
        )
        result, payload = await send_handshake(
            forged_lenenc,
            b"\xfe" + struct.pack("<Q", 1_000_000) + b"x" * 20,
        )
        assert result == "closed", payload

        result, payload = await send_handshake(
            CLIENT_PROTOCOL_41 | CLIENT_SECURE_CONNECTION | CLIENT_PLUGIN_AUTH,
            b"\xff" + b"x" * 20,
        )
        assert result == "closed", payload
    finally:
        await server.close()
        db.close()


def test_mysql_handshake_rejects_truncated_auth_response(tmp_path):
    asyncio.run(_mysql_auth_scenario(tmp_path))
