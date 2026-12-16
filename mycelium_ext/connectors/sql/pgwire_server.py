"""Minimal PostgreSQL wire protocol (v3) for the SQL slice.

This is not a full PostgreSQL server. It implements the startup handshake,
simple queries, and the common extended-query messages so a client can connect,
run SELECT, INSERT, UPDATE, and DELETE, and read the catalog. Authentication is
trust-only and must stay on a local or trusted network until a real auth story
exists.
"""

from __future__ import annotations

import asyncio
import json
import struct
from dataclasses import dataclass, field

import numpy as np

from ...adapters.sql.executor import Engine, Result, ResultColumn, SQLError
from ...adapters.sql.parser import SQLSyntaxError, split_statements

PROTOCOL_VERSION = 196608
SSL_REQUEST = 80877103
GSSENC_REQUEST = 80877104
CANCEL_REQUEST = 80877102
MAX_STARTUP_BYTES = 64 * 1024
MAX_MESSAGE_BYTES = 16 * 1024 * 1024


class ProtocolError(SQLError):
    """A malformed or oversized frontend frame; the stream cannot be resynced."""


def _i16(value: int) -> bytes:
    return struct.pack("!h", value)


def _i32(value: int) -> bytes:
    return struct.pack("!i", value)


def _cstring(value: str) -> bytes:
    return value.encode("utf-8") + b"\x00"


def _message(kind: bytes, payload: bytes = b"") -> bytes:
    return kind + _i32(len(payload) + 4) + payload


def _require(payload: bytes, offset: int, size: int) -> None:
    if offset < 0 or offset + size > len(payload):
        raise SQLSyntaxError("truncated frontend message")


def _read_i16(payload: bytes, offset: int) -> int:
    _require(payload, offset, 2)
    return struct.unpack_from("!h", payload, offset)[0]


def _read_i32(payload: bytes, offset: int) -> int:
    _require(payload, offset, 4)
    return struct.unpack_from("!i", payload, offset)[0]


def _encode_value(value) -> bytes | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return b"t" if value else b"f"
    if isinstance(value, bytes):
        return value
    if isinstance(value, np.ndarray):
        value = value.tolist()
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, separators=(",", ":"), default=str).encode("utf-8")
    return str(value).encode("utf-8")


@dataclass
class Prepared:
    sql: str
    param_oids: tuple[int, ...] = ()


@dataclass
class Portal:
    prepared: Prepared
    params: list = field(default_factory=list)
    result_formats: tuple[int, ...] = ()
    result: Result | None = None
    index: int = 0


class PgConnection:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, engine: Engine):
        self.reader = reader
        self.writer = writer
        self.engine = engine.fork()
        self.prepared: dict[str, Prepared] = {}
        self.portals: dict[str, Portal] = {}
        self.parameters = {
            "server_version": "16.0",
            "server_encoding": "UTF8",
            "client_encoding": "UTF8",
            "DateStyle": "ISO, MDY",
            "integer_datetimes": "on",
            "standard_conforming_strings": "on",
            "TimeZone": "UTC",
        }

    async def handle(self) -> None:
        try:
            if not await self._startup():
                return
            while True:
                try:
                    kind, payload = await self._read_message()
                    if kind == b"X":
                        return
                    if kind == b"Q":
                        await self._simple_query(payload)
                    elif kind == b"P":
                        await self._parse(payload)
                    elif kind == b"B":
                        await self._bind(payload)
                    elif kind == b"D":
                        await self._describe(payload)
                    elif kind == b"E":
                        await self._execute(payload)
                    elif kind == b"C":
                        await self._close(payload)
                    elif kind == b"S":
                        self._ready()
                        await self.writer.drain()
                    elif kind == b"H":
                        await self.writer.drain()
                    elif kind == b"p":
                        continue
                    else:
                        await self._error(
                            SQLError(
                                f"unsupported frontend message: {kind!r}", "08P01"
                            )
                        )
                        self._ready()
                except ProtocolError as error:
                    await self._error(error)
                    return
                except (SQLError, SQLSyntaxError, ValueError, struct.error) as error:
                    await self._error(error)
                    self._ready()
        except (asyncio.IncompleteReadError, ConnectionResetError, BrokenPipeError):
            return
        except (SQLError, SQLSyntaxError, ValueError, struct.error):
            return
        finally:
            self.engine.close_transaction()
            try:
                self.writer.close()
                await self.writer.wait_closed()
            except (ConnectionResetError, BrokenPipeError):
                pass

    async def _startup(self) -> bool:
        while True:
            header = await self.reader.readexactly(4)
            length = struct.unpack("!i", header)[0]
            if length < 8 or length > MAX_STARTUP_BYTES:
                return False
            payload = await self.reader.readexactly(length - 4)
            code = struct.unpack("!i", payload[:4])[0]
            if code in (SSL_REQUEST, GSSENC_REQUEST):
                self.writer.write(b"N")
                await self.writer.drain()
                continue
            if code == CANCEL_REQUEST:
                return False
            if code != PROTOCOL_VERSION:
                await self._error(SQLError(f"unsupported protocol version {code}", "0A000"))
                return False
            break
        self.writer.write(_message(b"R", _i32(0)))
        for name, value in self.parameters.items():
            self.writer.write(_message(b"S", _cstring(name) + _cstring(value)))
        self.writer.write(_message(b"K", _i32(1) + _i32(1)))
        self.writer.write(_message(b"Z", b"I"))
        await self.writer.drain()
        return True

    async def _read_message(self) -> tuple[bytes, bytes]:
        kind = await self.reader.readexactly(1)
        length = struct.unpack("!i", await self.reader.readexactly(4))[0]
        if length < 4 or length > MAX_MESSAGE_BYTES:
            raise ProtocolError(
                f"invalid frontend message length: {length}", "08P01"
            )
        payload = await self.reader.readexactly(length - 4)
        return kind, payload

    async def _simple_query(self, payload: bytes) -> None:
        sql = payload[:-1].decode("utf-8") if payload.endswith(b"\x00") else payload.decode("utf-8")
        statements = split_statements(sql, self.engine.adapter)
        if not statements:
            self.writer.write(_message(b"I"))
            self._ready()
            await self.writer.drain()
            return
        for statement in statements:
            try:
                result = self.engine.execute(statement)
            except (SQLError, SQLSyntaxError, ValueError) as error:
                await self._error(error)
                break
            else:
                self._result(result)
        self._ready()
        await self.writer.drain()

    async def _parse(self, payload: bytes) -> None:
        offset = 0
        name, offset = self._read_cstring(payload, offset)
        sql, offset = self._read_cstring(payload, offset)
        count = _read_i16(payload, offset)
        offset += 2
        if count < 0:
            raise SQLSyntaxError("negative parameter count")
        oids = []
        for _ in range(count):
            oids.append(_read_i32(payload, offset))
            offset += 4
        self.prepared[name] = Prepared(sql, tuple(oids))
        self.writer.write(_message(b"1"))
        await self.writer.drain()

    async def _bind(self, payload: bytes) -> None:
        offset = 0
        portal_name, offset = self._read_cstring(payload, offset)
        statement_name, offset = self._read_cstring(payload, offset)
        if statement_name not in self.prepared:
            await self._error(SQLError(f"prepared statement does not exist: {statement_name}", "26000"))
            return
        prepared = self.prepared[statement_name]
        format_count = _read_i16(payload, offset)
        offset += 2
        if format_count < 0:
            raise SQLSyntaxError("negative parameter format count")
        formats = []
        for _ in range(format_count):
            formats.append(_read_i16(payload, offset))
            offset += 2
        param_count = _read_i16(payload, offset)
        offset += 2
        if param_count < 0:
            raise SQLSyntaxError("negative parameter count")
        params = []
        for _ in range(param_count):
            length = _read_i32(payload, offset)
            offset += 4
            if length < 0:
                params.append(None)
            else:
                _require(payload, offset, length)
                raw = payload[offset : offset + length]
                offset += length
                params.append(raw.decode("utf-8", errors="replace"))
        result_format_count = _read_i16(payload, offset)
        offset += 2
        if result_format_count < 0:
            raise SQLSyntaxError("negative result format count")
        result_formats = []
        for _ in range(result_format_count):
            result_formats.append(_read_i16(payload, offset))
            offset += 2
        if any(value not in (0, 1) for value in formats):
            await self._error(SQLError("unknown parameter format code", "08P01"))
            return
        if any(value not in (0, 1) for value in result_formats):
            await self._error(SQLError("unknown result format code", "08P01"))
            return
        if any(value == 1 for value in formats):
            await self._error(SQLError("binary parameter format is not supported yet", "0A000"))
            return
        if any(value == 1 for value in result_formats):
            await self._error(SQLError("binary result format is not supported yet", "0A000"))
            return
        self.portals[portal_name] = Portal(prepared, params, tuple(result_formats))
        self.writer.write(_message(b"2"))
        await self.writer.drain()

    async def _describe(self, payload: bytes) -> None:
        if not payload:
            await self._error(SQLError("empty Describe message", "08P01"))
            return
        kind = payload[:1]
        name, _ = self._read_cstring(payload, 1)
        if kind == b"S":
            prepared = self.prepared.get(name)
            if prepared is None:
                await self._error(SQLError(f"prepared statement does not exist: {name}", "26000"))
                return
            self.writer.write(_message(b"t", _i16(len(prepared.param_oids)) + b"".join(_i32(oid) for oid in prepared.param_oids)))
            try:
                columns = self.engine.describe(prepared.sql)
            except (SQLError, SQLSyntaxError, ValueError) as error:
                await self._error(error)
                return
            self._row_description(columns)
        elif kind == b"P":
            portal = self.portals.get(name)
            if portal is None:
                await self._error(SQLError(f"portal does not exist: {name}", "34000"))
                return
            try:
                columns = self.engine.describe(portal.prepared.sql)
            except (SQLError, SQLSyntaxError, ValueError) as error:
                await self._error(error)
                return
            self._row_description(columns)
        else:
            await self._error(SQLError("Describe must name a statement or portal", "08P01"))
            return
        await self.writer.drain()

    async def _execute(self, payload: bytes) -> None:
        name, offset = self._read_cstring(payload, 0)
        max_rows = _read_i32(payload, offset)
        if max_rows < 0:
            raise SQLSyntaxError("max_rows must be non-negative")
        portal = self.portals.get(name)
        if portal is None:
            await self._error(SQLError(f"portal does not exist: {name}", "34000"))
            return
        if portal.result is None:
            try:
                portal.result = self.engine.execute(portal.prepared.sql, portal.params)
            except (SQLError, SQLSyntaxError, ValueError) as error:
                await self._error(error)
                return
        result = portal.result
        start = portal.index
        stop = len(result.rows) if max_rows <= 0 else min(len(result.rows), start + max_rows)
        for row in result.rows[start:stop]:
            self._data_row(row)
        portal.index = stop
        if max_rows > 0 and stop < len(result.rows):
            self.writer.write(_message(b"s"))
        else:
            self.writer.write(_message(b"C", _cstring(result.tag)))
        await self.writer.drain()

    async def _close(self, payload: bytes) -> None:
        if not payload:
            return
        kind = payload[:1]
        name, _ = self._read_cstring(payload, 1)
        if kind == b"S":
            self.prepared.pop(name, None)
        elif kind == b"P":
            self.portals.pop(name, None)
        self.writer.write(_message(b"3"))
        await self.writer.drain()

    def _result(self, result: Result) -> None:
        if result.columns:
            self._row_description(result.columns)
        for row in result.rows:
            self._data_row(row)
        self.writer.write(_message(b"C", _cstring(result.tag)))

    def _row_description(self, columns: tuple[ResultColumn, ...]) -> None:
        if not columns:
            self.writer.write(_message(b"n"))
            return
        payload = [_i16(len(columns))]
        for column in columns:
            payload.append(_cstring(column.name))
            payload.append(_i32(0))
            payload.append(_i16(0))
            payload.append(_i32(column.oid))
            payload.append(_i16(column.size))
            payload.append(_i32(-1))
            payload.append(_i16(0))
        self.writer.write(_message(b"T", b"".join(payload)))

    def _data_row(self, row: tuple) -> None:
        payload = [_i16(len(row))]
        for value in row:
            encoded = _encode_value(value)
            if encoded is None:
                payload.append(_i32(-1))
            else:
                payload.append(_i32(len(encoded)))
                payload.append(encoded)
        self.writer.write(_message(b"D", b"".join(payload)))

    def _ready(self) -> None:
        self.writer.write(
            _message(b"Z", self.engine.transaction_status.encode("ascii"))
        )

    async def _error(self, error: Exception) -> None:
        self.engine.fail_transaction()
        code = getattr(error, "code", "42601")
        message = str(error)
        payload = (
            b"S" + _cstring("ERROR")
            + b"V" + _cstring("ERROR")
            + b"C" + _cstring(code)
            + b"M" + _cstring(message)
            + b"\x00"
        )
        self.writer.write(_message(b"E", payload))
        await self.writer.drain()

    @staticmethod
    def _read_cstring(payload: bytes, offset: int) -> tuple[str, int]:
        if offset < 0 or offset > len(payload):
            raise SQLSyntaxError("truncated protocol string")
        end = payload.find(b"\x00", offset)
        if end < 0:
            raise SQLSyntaxError("unterminated protocol string")
        try:
            value = payload[offset:end].decode("utf-8")
        except UnicodeDecodeError as error:
            raise SQLSyntaxError("protocol string is not valid UTF-8") from error
        return value, end + 1


class PgServer:
    def __init__(self, engine: Engine, host: str = "127.0.0.1", port: int = 5432):
        self.engine = engine
        self.host = host
        self.port = port
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> "PgServer":
        self._server = await asyncio.start_server(self._handle, self.host, self.port)
        sockets = self._server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        return self

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await PgConnection(reader, writer, self.engine).handle()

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
