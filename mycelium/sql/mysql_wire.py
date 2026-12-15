"""Minimal MySQL wire protocol for the shared SQL engine.

This is the protocol door, not a second SQL engine. It accepts the MySQL
handshake, authenticates with trust-only ``mysql_native_password``, and maps
``COM_QUERY`` onto :class:`mycelium.sql.executor.Engine` using the ``mysql``
grammar dialect.

The first slice supports text result sets, ``COM_PING``, ``COM_INIT_DB``,
``COM_QUIT``, and multi-statement queries. Prepared statements, TLS, and
compression are rejected with clear errors.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import struct
from dataclasses import dataclass

import numpy as np

from .executor import Engine, Result, ResultColumn, SQLError
from .parser import SQLSyntaxError, split_statements
from .types import OID_BOOL, OID_FLOAT8, OID_INT4, OID_INT8, OID_JSON, OID_TEXT

PROTOCOL_VERSION = 10
SERVER_VERSION = "8.0.36-mycelium"
AUTH_PLUGIN = "mysql_native_password"
CHARSET_UTF8 = 0x21
MAX_PACKET_BYTES = 16 * 1024 * 1024

CLIENT_LONG_PASSWORD = 0x00000001
CLIENT_LONG_FLAG = 0x00000004
CLIENT_CONNECT_WITH_DB = 0x00000008
CLIENT_PROTOCOL_41 = 0x00000200
CLIENT_SSL = 0x00000800
CLIENT_TRANSACTIONS = 0x00002000
CLIENT_SECURE_CONNECTION = 0x00008000
CLIENT_MULTI_STATEMENTS = 0x00010000
CLIENT_MULTI_RESULTS = 0x00020000
CLIENT_PLUGIN_AUTH = 0x00080000
CLIENT_CONNECT_ATTRS = 0x00100000
CLIENT_PLUGIN_AUTH_LENENC_CLIENT_DATA = 0x00200000

SERVER_CAPABILITIES = (
    CLIENT_LONG_PASSWORD
    | CLIENT_LONG_FLAG
    | CLIENT_CONNECT_WITH_DB
    | CLIENT_PROTOCOL_41
    | CLIENT_TRANSACTIONS
    | CLIENT_SECURE_CONNECTION
    | CLIENT_MULTI_STATEMENTS
    | CLIENT_MULTI_RESULTS
    | CLIENT_PLUGIN_AUTH
    | CLIENT_PLUGIN_AUTH_LENENC_CLIENT_DATA
)

SERVER_STATUS_IN_TRANS = 0x0001
SERVER_STATUS_AUTOCOMMIT = 0x0002
SERVER_STATUS_MORE_RESULTS_EXISTS = 0x0008

COM_QUIT = 0x01
COM_INIT_DB = 0x02
COM_QUERY = 0x03
COM_FIELD_LIST = 0x04
COM_PING = 0x0E
COM_PROCESS_KILL = 0x0C
COM_DEBUG = 0x0D
COM_STATISTICS = 0x09
COM_STMT_PREPARE = 0x16
COM_STMT_EXECUTE = 0x17
COM_SET_OPTION = 0x1B
COM_RESET_CONNECTION = 0x1F

MYSQL_TYPE_TINY = 0x01
MYSQL_TYPE_LONGLONG = 0x08
MYSQL_TYPE_DOUBLE = 0x05
MYSQL_TYPE_VAR_STRING = 0xFD
MYSQL_TYPE_JSON = 0xF5


class MySQLProtocolError(SQLError):
    """A malformed or oversized MySQL frame; the stream cannot be resynced."""


def _i16(value: int) -> bytes:
    return struct.pack("<H", value & 0xFFFF)


def _i32(value: int) -> bytes:
    return struct.pack("<I", value & 0xFFFFFFFF)


def _packet(payload: bytes, sequence: int) -> bytes:
    if len(payload) > 0xFFFFFF:
        raise MySQLProtocolError("MySQL packet exceeds 16 MiB", "08S01")
    return len(payload).to_bytes(3, "little") + bytes([sequence & 0xFF]) + payload


def _lenenc_int(value: int) -> bytes:
    if value < 0:
        raise ValueError("length-encoded integer cannot be negative")
    if value < 0xFB:
        return bytes([value])
    if value < 0x10000:
        return b"\xfc" + struct.pack("<H", value)
    if value < 0x1000000:
        return b"\xfd" + value.to_bytes(3, "little")
    return b"\xfe" + struct.pack("<Q", value)


def _lenenc_str(value: str | bytes) -> bytes:
    raw = value.encode("utf-8") if isinstance(value, str) else value
    return _lenenc_int(len(raw)) + raw


def _read_lenenc_int(payload: bytes, offset: int) -> tuple[int, int]:
    if offset >= len(payload):
        raise MySQLProtocolError("truncated length-encoded integer", "08S01")
    first = payload[offset]
    offset += 1
    if first < 0xFB:
        return first, offset
    if first == 0xFC:
        if offset + 2 > len(payload):
            raise MySQLProtocolError("truncated length-encoded integer", "08S01")
        return struct.unpack_from("<H", payload, offset)[0], offset + 2
    if first == 0xFD:
        if offset + 3 > len(payload):
            raise MySQLProtocolError("truncated length-encoded integer", "08S01")
        return int.from_bytes(payload[offset : offset + 3], "little"), offset + 3
    if first == 0xFE:
        if offset + 8 > len(payload):
            raise MySQLProtocolError("truncated length-encoded integer", "08S01")
        return struct.unpack_from("<Q", payload, offset)[0], offset + 8
    raise MySQLProtocolError("invalid length-encoded integer", "08S01")


def _read_cstring(payload: bytes, offset: int) -> tuple[str, int]:
    end = payload.find(b"\x00", offset)
    if end < 0:
        raise MySQLProtocolError("unterminated protocol string", "08S01")
    try:
        value = payload[offset:end].decode("utf-8")
    except UnicodeDecodeError as error:
        raise MySQLProtocolError("protocol string is not valid UTF-8", "08S01") from error
    return value, end + 1


def _encode_value(value) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return b"1" if value else b"0"
    if isinstance(value, bytes):
        return value
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), default=str).encode("utf-8")
    if isinstance(value, float):
        return format(value, ".17g").encode("utf-8")
    return str(value).encode("utf-8")


def _mysql_type(column: ResultColumn) -> tuple[int, int, int]:
    """Return (type, display_length, decimals)."""
    if column.oid == OID_BOOL:
        return MYSQL_TYPE_TINY, 1, 0
    if column.oid in (OID_INT4, OID_INT8):
        return MYSQL_TYPE_LONGLONG, 20, 0
    if column.oid == OID_FLOAT8:
        return MYSQL_TYPE_DOUBLE, 22, 31
    if column.oid == OID_JSON:
        return MYSQL_TYPE_JSON, 0xFFFFFFFF, 0
    return MYSQL_TYPE_VAR_STRING, 1024, 0


def _affected_rows(tag: str) -> int:
    parts = tag.split()
    if not parts:
        return 0
    if parts[0] == "INSERT" and len(parts) >= 3 and parts[-1].isdigit():
        return int(parts[-1])
    if parts[0] in {"UPDATE", "DELETE"} and len(parts) >= 2 and parts[-1].isdigit():
        return int(parts[-1])
    return 0


@dataclass(frozen=True)
class ClientHandshake:
    capabilities: int
    max_packet: int
    charset: int
    username: str
    database: str
    auth_plugin: str


class MySqlConnection:
    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        engine: Engine,
        *,
        connection_id: int = 1,
    ):
        self.reader = reader
        self.writer = writer
        self.engine = engine.fork()
        self.connection_id = connection_id
        self.sequence = 0
        self.capabilities = SERVER_CAPABILITIES
        self.database = "mycelium"
        self.salt = secrets.token_bytes(20)

    async def handle(self) -> None:
        try:
            await self._handshake()
            while True:
                sequence, payload = await self._read_packet()
                if not payload:
                    await self._error(SQLError("empty command packet", "08S01"))
                    continue
                self.sequence = sequence
                command = payload[0]
                if command == COM_QUIT:
                    return
                if command == COM_QUERY:
                    await self._query(payload[1:])
                elif command == COM_PING:
                    self._write(self._ok())
                elif command == COM_INIT_DB:
                    self.database = payload[1:].decode("utf-8", errors="replace") or "mycelium"
                    self._write(self._ok())
                elif command == COM_STATISTICS:
                    self._write(
                        b"Uptime: 0  Threads: 1  Questions: 0  Slow queries: 0"
                    )
                elif command == COM_SET_OPTION:
                    self._write(self._eof())
                elif command == COM_RESET_CONNECTION:
                    self.engine.close_transaction()
                    self._write(self._ok())
                elif command in (COM_PROCESS_KILL,):
                    self._write(self._ok())
                elif command in (COM_DEBUG, COM_FIELD_LIST):
                    self._write(self._eof())
                elif command in (COM_STMT_PREPARE, COM_STMT_EXECUTE):
                    await self._error(
                        SQLError(
                            "prepared statements are not supported yet",
                            "0A000",
                        )
                    )
                else:
                    await self._error(
                        SQLError(
                            f"unsupported MySQL command: {command}",
                            "0A000",
                        )
                    )
                await self.writer.drain()
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
            return
        except (MySQLProtocolError, SQLError, SQLSyntaxError, ValueError, struct.error):
            return
        finally:
            self.engine.close_transaction()
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except (ConnectionResetError, BrokenPipeError):
                pass

    async def _handshake(self) -> None:
        self.sequence = -1
        self._write(self._handshake_packet())
        await self.writer.drain()
        sequence, payload = await self._read_packet()
        self.sequence = sequence
        if len(payload) == 32 and struct.unpack_from("<I", payload, 0)[0] & CLIENT_SSL:
            await self._error(
                SQLError("TLS is not supported; connect without SSL", "08S01")
            )
            raise MySQLProtocolError("TLS requested", "08S01")
        client = self._parse_handshake_response(payload)
        if not client.capabilities & CLIENT_PROTOCOL_41:
            await self._error(SQLError("MySQL protocol 4.1 is required", "08S01"))
            raise MySQLProtocolError("protocol 4.1 required", "08S01")
        self.capabilities = client.capabilities & SERVER_CAPABILITIES
        self.database = client.database or "mycelium"
        if client.auth_plugin and client.auth_plugin != AUTH_PLUGIN:
            self._write(
                b"\xfe"
                + AUTH_PLUGIN.encode("ascii")
                + b"\x00"
                + self.salt
                + b"\x00"
            )
            await self.writer.drain()
            sequence, _ = await self._read_packet()
            self.sequence = sequence
        self._write(self._ok())

    def _handshake_packet(self) -> bytes:
        capabilities = SERVER_CAPABILITIES
        payload = (
            bytes([PROTOCOL_VERSION])
            + SERVER_VERSION.encode("ascii")
            + b"\x00"
            + _i32(self.connection_id)
            + self.salt[:8]
            + b"\x00"
            + _i16(capabilities & 0xFFFF)
            + bytes([CHARSET_UTF8])
            + _i16(SERVER_STATUS_AUTOCOMMIT)
            + _i16(capabilities >> 16)
            + bytes([len(self.salt) + 1])
            + b"\x00" * 10
            + self.salt[8:]
            + b"\x00"
            + AUTH_PLUGIN.encode("ascii")
            + b"\x00"
        )
        return payload

    def _parse_handshake_response(self, payload: bytes) -> ClientHandshake:
        if len(payload) < 32:
            raise MySQLProtocolError("truncated handshake response", "08S01")
        capabilities = struct.unpack_from("<I", payload, 0)[0]
        max_packet = struct.unpack_from("<I", payload, 4)[0]
        charset = payload[8]
        offset = 9 + 23
        username, offset = _read_cstring(payload, offset)
        if capabilities & CLIENT_PLUGIN_AUTH_LENENC_CLIENT_DATA:
            length, offset = _read_lenenc_int(payload, offset)
            auth_response = payload[offset : offset + length]
            offset += length
        elif capabilities & CLIENT_SECURE_CONNECTION:
            if offset >= len(payload):
                raise MySQLProtocolError("truncated auth response", "08S01")
            length = payload[offset]
            offset += 1
            auth_response = payload[offset : offset + length]
            offset += length
        else:
            auth_response, offset = _read_cstring(payload, offset)
        database = ""
        if capabilities & CLIENT_CONNECT_WITH_DB:
            database, offset = _read_cstring(payload, offset)
        plugin = ""
        if capabilities & CLIENT_PLUGIN_AUTH and offset < len(payload):
            plugin, offset = _read_cstring(payload, offset)
        if len(auth_response) not in (0, 20):
            raise MySQLProtocolError("invalid mysql_native_password response", "08S01")
        return ClientHandshake(
            capabilities=capabilities,
            max_packet=max_packet,
            charset=charset,
            username=username,
            database=database,
            auth_plugin=plugin,
        )

    async def _query(self, payload: bytes) -> None:
        try:
            sql = payload.decode("utf-8")
        except UnicodeDecodeError:
            await self._error(SQLError("query is not valid UTF-8", "08S01"))
            return
        statements = split_statements(sql, self.engine.dialect)
        if not statements:
            self._write(self._ok())
            return
        if len(statements) > 1 and not self.capabilities & CLIENT_MULTI_STATEMENTS:
            await self._error(
                SQLError("multiple statements require CLIENT_MULTI_STATEMENTS", "42601")
            )
            return
        for index, statement in enumerate(statements):
            more = index < len(statements) - 1
            try:
                result = self.engine.execute(statement)
            except (SQLError, SQLSyntaxError, ValueError) as error:
                await self._error(error)
                return
            self._write_result(result, more_results=more)
        await self.writer.drain()

    def _write_result(self, result: Result, *, more_results: bool = False) -> None:
        status = self._status(more_results)
        if result.columns:
            self._write(_lenenc_int(len(result.columns)))
            for column in result.columns:
                self._write(self._column_definition(column))
            self._write(self._eof(status))
            for row in result.rows:
                self._write(self._row(row))
            self._write(self._eof(status))
            return
        self._write(
            self._ok(
                affected_rows=_affected_rows(result.tag),
                status=status,
                info=result.tag,
            )
        )

    def _column_definition(self, column: ResultColumn) -> bytes:
        type_code, display_length, decimals = _mysql_type(column)
        charset = 0x3F if type_code in (
            MYSQL_TYPE_TINY,
            MYSQL_TYPE_LONGLONG,
            MYSQL_TYPE_DOUBLE,
        ) else CHARSET_UTF8
        return (
            _lenenc_str("def")
            + _lenenc_str("")
            + _lenenc_str("")
            + _lenenc_str("")
            + _lenenc_str(column.name)
            + _lenenc_str(column.name)
            + b"\x0c"
            + _i16(charset)
            + _i32(display_length)
            + bytes([type_code])
            + _i16(0)
            + bytes([decimals])
            + b"\x00\x00"
        )

    def _row(self, row: tuple) -> bytes:
        payload = []
        for value in row:
            encoded = _encode_value(value)
            if encoded is None:
                payload.append(b"\xfb")
            else:
                payload.append(_lenenc_str(encoded))
        return b"".join(payload)

    def _status(self, more_results: bool) -> int:
        status = SERVER_STATUS_AUTOCOMMIT
        if self.engine.in_transaction:
            status |= SERVER_STATUS_IN_TRANS
        if more_results:
            status |= SERVER_STATUS_MORE_RESULTS_EXISTS
        return status

    def _ok(
        self,
        *,
        affected_rows: int = 0,
        last_insert_id: int = 0,
        status: int | None = None,
        info: str = "",
    ) -> bytes:
        payload = (
            b"\x00"
            + _lenenc_int(affected_rows)
            + _lenenc_int(last_insert_id)
            + _i16(self._status(False) if status is None else status)
            + _i16(0)
        )
        if info:
            payload += info.encode("utf-8")
        return payload

    def _eof(self, status: int | None = None) -> bytes:
        return b"\xfe" + _i16(0) + _i16(self._status(False) if status is None else status)

    async def _error(self, error: Exception) -> None:
        self.engine.fail_transaction()
        sqlstate = getattr(error, "code", "42601")
        code = self.engine.dialect.error_code(sqlstate)
        message = str(error)
        payload = (
            b"\xff"
            + _i16(code)
            + b"#"
            + sqlstate.encode("ascii", errors="replace")[:5].ljust(5, b"0")
            + message.encode("utf-8", errors="replace")
        )
        self._write(payload)
        await self.writer.drain()

    async def _read_packet(self) -> tuple[int, bytes]:
        header = await self.reader.readexactly(4)
        length = int.from_bytes(header[:3], "little")
        sequence = header[3]
        if length > MAX_PACKET_BYTES:
            raise MySQLProtocolError(
                f"MySQL packet exceeds {MAX_PACKET_BYTES} bytes", "08S01"
            )
        payload = await self.reader.readexactly(length)
        return sequence, payload

    def _write(self, payload: bytes) -> None:
        self.sequence = (self.sequence + 1) & 0xFF
        self.writer.write(_packet(payload, self.sequence))


class MySqlServer:
    def __init__(self, engine: Engine, host: str = "127.0.0.1", port: int = 3306):
        self.engine = engine
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None
        self._next_connection_id = 1

    async def start(self) -> "MySqlServer":
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        sockets = self._server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        return self

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        connection_id = self._next_connection_id
        self._next_connection_id += 1
        await MySqlConnection(
            reader, writer, self.engine, connection_id=connection_id
        ).handle()

    async def serve_forever(self) -> None:
        if self._server is None:
            await self.start()
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def close(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None
