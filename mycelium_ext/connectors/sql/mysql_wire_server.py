"""Minimal MySQL wire protocol for the shared SQL engine.

This is a wire protocol adapter, not a second SQL engine. It accepts the MySQL
handshake, authenticates with trust-only ``mysql_native_password``, and maps
``COM_QUERY`` onto :class:`mycelium_ext.adapters.sql.executor.Engine` using the ``mysql``
grammar dialect.

It supports text and binary result sets, ``COM_PING``, ``COM_INIT_DB``,
``COM_QUIT``, multi-statement queries, ``COM_FIELD_LIST``, and server-side
prepared statements. TLS and compression are rejected; terminate TLS at a
trusted proxy instead.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import struct
from dataclasses import dataclass, fields, is_dataclass

import numpy as np

from ...adapters.sql.executor import Engine, Result, ResultColumn, SQLError
from ...adapters.sql.parser import Param, SQLSyntaxError, parse, split_statements
from ...adapters.sql.types import OID_BOOL, OID_FLOAT8, OID_INT4, OID_INT8, OID_JSON, OID_TEXT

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
CLIENT_PS_MULTI_RESULTS = 0x00040000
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
    | CLIENT_PS_MULTI_RESULTS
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
COM_STMT_SEND_LONG_DATA = 0x18
COM_STMT_CLOSE = 0x19
COM_STMT_RESET = 0x1A
COM_SET_OPTION = 0x1B
COM_STMT_FETCH = 0x1C
COM_RESET_CONNECTION = 0x1F

MYSQL_TYPE_DECIMAL = 0x00
MYSQL_TYPE_TINY = 0x01
MYSQL_TYPE_SHORT = 0x02
MYSQL_TYPE_LONG = 0x03
MYSQL_TYPE_FLOAT = 0x04
MYSQL_TYPE_DOUBLE = 0x05
MYSQL_TYPE_NULL = 0x06
MYSQL_TYPE_TIMESTAMP = 0x07
MYSQL_TYPE_LONGLONG = 0x08
MYSQL_TYPE_INT24 = 0x09
MYSQL_TYPE_DATE = 0x0A
MYSQL_TYPE_TIME = 0x0B
MYSQL_TYPE_DATETIME = 0x0C
MYSQL_TYPE_YEAR = 0x0D
MYSQL_TYPE_VARCHAR = 0x0F
MYSQL_TYPE_BIT = 0x10
MYSQL_TYPE_JSON = 0xF5
MYSQL_TYPE_NEWDECIMAL = 0xF6
MYSQL_TYPE_TINY_BLOB = 0xF9
MYSQL_TYPE_MEDIUM_BLOB = 0xFA
MYSQL_TYPE_LONG_BLOB = 0xFB
MYSQL_TYPE_BLOB = 0xFC
MYSQL_TYPE_VAR_STRING = 0xFD
MYSQL_TYPE_STRING = 0xFE

STRING_TYPES = {
    MYSQL_TYPE_DECIMAL,
    MYSQL_TYPE_NEWDECIMAL,
    MYSQL_TYPE_VARCHAR,
    MYSQL_TYPE_JSON,
    MYSQL_TYPE_TINY_BLOB,
    MYSQL_TYPE_MEDIUM_BLOB,
    MYSQL_TYPE_LONG_BLOB,
    MYSQL_TYPE_BLOB,
    MYSQL_TYPE_VAR_STRING,
    MYSQL_TYPE_STRING,
}
INTEGER_TYPES = {
    MYSQL_TYPE_TINY: ("<b", 1),
    MYSQL_TYPE_SHORT: ("<h", 2),
    MYSQL_TYPE_LONG: ("<i", 4),
    MYSQL_TYPE_INT24: (None, 3),
    MYSQL_TYPE_LONGLONG: ("<q", 8),
}
UNSIGNED_INTEGER_FORMATS = {
    MYSQL_TYPE_TINY: "<B",
    MYSQL_TYPE_SHORT: "<H",
    MYSQL_TYPE_LONG: "<I",
    MYSQL_TYPE_LONGLONG: "<Q",
}
MAX_PREPARED_STATEMENTS = 1024


class MySQLProtocolError(SQLError):
    """A malformed or oversized MySQL frame; the stream cannot be resynced."""


_QUERY_ERRORS = (
    SQLError,
    SQLSyntaxError,
    ValueError,
    OverflowError,
    RecursionError,
    MemoryError,
)
_DECODE_ERRORS = (MySQLProtocolError, ValueError, struct.error)
_CONNECTION_ERRORS = (*_QUERY_ERRORS, struct.error)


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


def _read_lenenc_bytes(payload: bytes, offset: int) -> tuple[bytes, int]:
    length, offset = _read_lenenc_int(payload, offset)
    end = offset + length
    if end > len(payload):
        raise MySQLProtocolError("truncated length-encoded value", "08S01")
    return payload[offset:end], end


def _count_params(value) -> int:
    if isinstance(value, Param):
        return 1
    if is_dataclass(value):
        return sum(_count_params(getattr(value, field.name)) for field in fields(value))
    if isinstance(value, (tuple, list)):
        return sum(_count_params(item) for item in value)
    return 0


def _binary_value(value, column: ResultColumn) -> bytes:
    type_code, _, _ = _mysql_type(column)
    if type_code == MYSQL_TYPE_TINY:
        return struct.pack("<b", 1 if value else 0)
    if type_code == MYSQL_TYPE_LONGLONG:
        try:
            number = int(value)
        except (TypeError, ValueError, OverflowError) as error:
            raise SQLError(
                "integer value is out of range for the binary protocol", "22003"
            ) from error
        if not -(1 << 63) <= number <= (1 << 63) - 1:
            raise SQLError(
                "integer value is out of range for the binary protocol", "22003"
            )
        return struct.pack("<q", number)
    if type_code == MYSQL_TYPE_DOUBLE:
        return struct.pack("<d", float(value))
    encoded = _encode_value(value)
    return _lenenc_str(encoded if encoded is not None else b"")


def _encode_value(value) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value.encode("utf-8")
    if isinstance(value, bool):
        return b"1" if value else b"0"
    if isinstance(value, bytes):
        return value
    if isinstance(value, float):
        return format(value, ".17g").encode("utf-8")
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), default=str).encode("utf-8")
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


@dataclass
class PreparedStatement:
    sql: str
    num_params: int
    columns: tuple[ResultColumn, ...]
    param_types: tuple[tuple[int, bool], ...] | None = None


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
        self.prepared: dict[int, PreparedStatement] = {}
        self._next_statement_id = 1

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
                    self.engine.close()
                    self.prepared.clear()
                    self._write(self._ok())
                elif command in (COM_PROCESS_KILL,):
                    self._write(self._ok())
                elif command == COM_DEBUG:
                    self._write(self._eof())
                elif command == COM_FIELD_LIST:
                    await self._field_list(payload[1:])
                elif command == COM_STMT_PREPARE:
                    await self._prepare(payload[1:])
                elif command == COM_STMT_EXECUTE:
                    await self._execute_prepared(payload[1:])
                elif command == COM_STMT_CLOSE:
                    await self._close_prepared(payload[1:])
                elif command == COM_STMT_RESET:
                    await self._reset_prepared(payload[1:])
                elif command in (COM_STMT_SEND_LONG_DATA, COM_STMT_FETCH):
                    await self._error(
                        SQLError(
                            "prepared statement long data and cursors are not supported",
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
        except _CONNECTION_ERRORS:
            return
        finally:
            self.engine.close_transaction()
            self.engine.close()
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
                SQLError(
                    "TLS is not terminated in-process; terminate TLS at a trusted proxy",
                    "08S01",
                )
            )
            raise MySQLProtocolError("TLS requested", "08S01")
        client = self._parse_handshake_response(payload)
        if client.capabilities & CLIENT_SSL:
            await self._error(
                SQLError(
                    "TLS is not terminated in-process; terminate TLS at a trusted proxy",
                    "08S01",
                )
            )
            raise MySQLProtocolError("TLS requested", "08S01")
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
            if offset + length > len(payload):
                raise MySQLProtocolError("truncated auth response", "08S01")
            auth_response = payload[offset : offset + length]
            offset += length
        elif capabilities & CLIENT_SECURE_CONNECTION:
            if offset >= len(payload):
                raise MySQLProtocolError("truncated auth response", "08S01")
            length = payload[offset]
            offset += 1
            if offset + length > len(payload):
                raise MySQLProtocolError("truncated auth response", "08S01")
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
        statements = split_statements(sql, self.engine.adapter)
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
            except _QUERY_ERRORS as error:
                await self._error(error)
                return
            self._write_result(result, more_results=more)
        await self.writer.drain()

    async def _field_list(self, payload: bytes) -> None:
        try:
            table_name, offset = _read_cstring(payload, 0)
            pattern, offset = _read_cstring(payload, offset)
        except (MySQLProtocolError, ValueError) as error:
            await self._error(error)
            return
        try:
            columns = self.engine.field_list(table_name, pattern)
        except _QUERY_ERRORS as error:
            await self._error(error)
            return
        for column in columns:
            self._write(self._column_definition(column))
        self._write(self._eof())
        await self.writer.drain()

    async def _prepare(self, payload: bytes) -> None:
        try:
            sql = payload.decode("utf-8")
            statement = parse(sql, self.engine.adapter)
            num_params = _count_params(statement)
            columns = self.engine.describe(sql)
        except _QUERY_ERRORS as error:
            await self._error(error)
            return
        if len(self.prepared) >= MAX_PREPARED_STATEMENTS:
            await self._error(
                SQLError("too many prepared statements on this connection", "0A000")
            )
            return
        statement_id = self._next_statement_id
        self._next_statement_id = (self._next_statement_id + 1) & 0xFFFFFFFF
        self.prepared[statement_id] = PreparedStatement(sql, num_params, columns)
        self._write(
            b"\x00"
            + _i32(statement_id)
            + _i16(len(columns))
            + _i16(num_params)
            + b"\x00"
            + _i16(0)
        )
        parameter_column = ResultColumn("?", OID_TEXT, -1)
        for _ in range(num_params):
            self._write(self._column_definition(parameter_column))
        if num_params:
            self._write(self._eof())
        for column in columns:
            self._write(self._column_definition(column))
        if columns:
            self._write(self._eof())
        await self.writer.drain()

    async def _execute_prepared(self, payload: bytes) -> None:
        if len(payload) < 9:
            await self._error(MySQLProtocolError("truncated COM_STMT_EXECUTE", "08S01"))
            return
        statement_id = struct.unpack_from("<I", payload, 0)[0]
        flags = payload[4]
        iteration_count = struct.unpack_from("<I", payload, 5)[0]
        statement = self.prepared.get(statement_id)
        if statement is None:
            await self._error(
                SQLError("unknown prepared statement handler", "0A000")
            )
            return
        if flags:
            await self._error(SQLError("prepared statement cursors are not supported", "0A000"))
            return
        if iteration_count != 1:
            await self._error(
                SQLError("prepared statement iteration count must be 1", "0A000")
            )
            return
        null_length = (statement.num_params + 7) // 8
        offset = 9
        if statement.num_params:
            if offset + null_length + 1 > len(payload):
                await self._error(
                    MySQLProtocolError("truncated COM_STMT_EXECUTE", "08S01")
                )
                return
            null_bitmap = payload[offset : offset + null_length]
            offset += null_length
            new_params_bound = payload[offset]
            offset += 1
        else:
            null_bitmap = b""
            new_params_bound = 0
        if new_params_bound not in (0, 1):
            await self._error(
                MySQLProtocolError("invalid parameter type bound flag", "08S01")
            )
            return
        if new_params_bound:
            types = []
            for _ in range(statement.num_params):
                if offset + 2 > len(payload):
                    await self._error(
                        MySQLProtocolError("truncated parameter types", "08S01")
                    )
                    return
                types.append((payload[offset], bool(payload[offset + 1] & 0x80)))
                offset += 2
            statement.param_types = tuple(types)
        if statement.num_params and statement.param_types is None:
            await self._error(
                SQLError("prepared statement has no bound parameter types", "0A000")
            )
            return
        params = []
        try:
            for index, (type_code, unsigned) in enumerate(statement.param_types or ()):
                if null_bitmap[index // 8] & (1 << (index % 8)):
                    params.append(None)
                    continue
                value, offset = self._decode_param(
                    payload, offset, type_code, unsigned
                )
                params.append(value)
        except _DECODE_ERRORS as error:
            await self._error(error)
            return
        if offset != len(payload):
            await self._error(
                MySQLProtocolError("trailing bytes in COM_STMT_EXECUTE", "08S01")
            )
            return
        try:
            result = self.engine.execute(statement.sql, params)
        except _QUERY_ERRORS as error:
            await self._error(error)
            return
        try:
            self._write_result(result, binary=True)
        except SQLError as error:
            await self._error(error)
            return
        except struct.error:
            await self._error(
                SQLError(
                    "value cannot be encoded in the MySQL binary protocol",
                    "22003",
                )
            )
            return
        await self.writer.drain()

    async def _close_prepared(self, payload: bytes) -> None:
        if len(payload) >= 4:
            self.prepared.pop(struct.unpack_from("<I", payload, 0)[0], None)

    async def _reset_prepared(self, payload: bytes) -> None:
        if len(payload) < 4:
            await self._error(MySQLProtocolError("truncated COM_STMT_RESET", "08S01"))
            return
        statement = self.prepared.get(struct.unpack_from("<I", payload, 0)[0])
        if statement is None:
            await self._error(
                SQLError("unknown prepared statement handler", "0A000")
            )
            return
        statement.param_types = None
        self._write(self._ok())
        await self.writer.drain()

    def _decode_param(
        self, payload: bytes, offset: int, type_code: int, unsigned: bool = False
    ):
        if type_code == MYSQL_TYPE_NULL:
            return None, offset
        if type_code in INTEGER_TYPES:
            fmt, size = INTEGER_TYPES[type_code]
            if offset + size > len(payload):
                raise MySQLProtocolError("truncated integer parameter", "08S01")
            if fmt is None:
                value = int.from_bytes(
                    payload[offset : offset + size], "little", signed=not unsigned
                )
            elif unsigned:
                value = struct.unpack_from(
                    UNSIGNED_INTEGER_FORMATS[type_code], payload, offset
                )[0]
            else:
                value = struct.unpack_from(fmt, payload, offset)[0]
            return value, offset + size
        if type_code == MYSQL_TYPE_FLOAT:
            if offset + 4 > len(payload):
                raise MySQLProtocolError("truncated float parameter", "08S01")
            return struct.unpack_from("<f", payload, offset)[0], offset + 4
        if type_code == MYSQL_TYPE_DOUBLE:
            if offset + 8 > len(payload):
                raise MySQLProtocolError("truncated double parameter", "08S01")
            return struct.unpack_from("<d", payload, offset)[0], offset + 8
        if type_code == MYSQL_TYPE_BIT:
            raw, offset = _read_lenenc_bytes(payload, offset)
            return int.from_bytes(raw, "big"), offset
        if type_code in STRING_TYPES:
            raw, offset = _read_lenenc_bytes(payload, offset)
            if type_code in (
                MYSQL_TYPE_TINY_BLOB,
                MYSQL_TYPE_MEDIUM_BLOB,
                MYSQL_TYPE_LONG_BLOB,
                MYSQL_TYPE_BLOB,
            ):
                return raw, offset
            text = raw.decode("utf-8")
            if type_code in (MYSQL_TYPE_DECIMAL, MYSQL_TYPE_NEWDECIMAL):
                try:
                    return float(text), offset
                except ValueError:
                    return text, offset
            return text, offset
        raise SQLError(
            f"unsupported MySQL parameter type: 0x{type_code:02x}", "0A000"
        )

    def _write_result(
        self, result: Result, *, more_results: bool = False, binary: bool = False
    ) -> None:
        status = self._status(more_results)
        if result.columns:
            payloads = [_lenenc_int(len(result.columns))]
            payloads.extend(
                self._column_definition(column) for column in result.columns
            )
            payloads.append(self._eof(status))
            if binary:
                payloads.extend(
                    self._binary_row(row, result.columns)
                    for row in result.rows
                )
            else:
                payloads.extend(self._row(row) for row in result.rows)
            payloads.append(self._eof(status))
            self.writer.write(self._packets(payloads))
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
                payload.append(_lenenc_int(len(encoded)))
                payload.append(encoded)
        return b"".join(payload)

    def _binary_row(
        self, row: tuple, columns: tuple[ResultColumn, ...]
    ) -> bytes:
        # The binary result row null bitmap reserves its first two bits, so a
        # column at index n uses bit n + 2 and the packet carries
        # (columns + 7 + 2) // 8 bitmap bytes.
        null_bitmap = bytearray((len(columns) + 7 + 2) // 8)
        values = []
        for index, (value, column) in enumerate(zip(row, columns)):
            if value is None:
                bit = index + 2
                null_bitmap[bit // 8] |= 1 << (bit % 8)
            else:
                values.append(_binary_value(value, column))
        return b"\x00" + bytes(null_bitmap) + b"".join(values)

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
        if isinstance(error, OverflowError):
            sqlstate = "22003"
        elif isinstance(error, RecursionError):
            sqlstate = "54001"
        elif isinstance(error, MemoryError):
            sqlstate = "54000"
        else:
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

    def _packets(self, payloads) -> bytes:
        parts = []
        for payload in payloads:
            self.sequence = (self.sequence + 1) & 0xFF
            parts.append(_packet(payload, self.sequence))
        return b"".join(parts)

    def _write(self, payload: bytes) -> None:
        self.writer.write(self._packets((payload,)))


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
