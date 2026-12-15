"""Cloudflare D1-style JSON connector over the SQLite adapter."""

from __future__ import annotations

import time

from ..executor import SQLError
from ..parser import (
    CreateTableStatement,
    DeleteStatement,
    DiscardStatement,
    DropTableStatement,
    ExplainStatement,
    InsertStatement,
    PragmaStatement,
    SavepointStatement,
    SelectStatement,
    SetStatement,
    ShowStatement,
    TransactionStatement,
    UpdateStatement,
    parse,
)
from .base import ConnectorSpec
from .values import database_bytes, jsonable

MAX_LIMIT = 1000
D1_MAX_BATCH = 100
D1_WRITE_STATEMENTS = (
    InsertStatement,
    UpdateStatement,
    DeleteStatement,
    CreateTableStatement,
    DropTableStatement,
)
D1_READ_STATEMENTS = (SelectStatement, PragmaStatement)
D1_UNSUPPORTED_STATEMENTS = (
    ExplainStatement,
    ShowStatement,
    SetStatement,
    DiscardStatement if False else ExplainStatement,
)


class D1Mixin:
    """Route helpers mixed into ``mycelium.http_api._Handler``."""

    def _d1(self, endpoint: str):
        try:
            return self._d1_inner(endpoint)
        except SQLError as error:
            self._d1_error(400, str(error), error.code)
        except PermissionError as error:
            self._d1_error(403, str(error), "42501")
        except (ValueError, TypeError, KeyError) as error:
            self._d1_error(400, str(error), "22023")

    def _d1_inner(self, endpoint: str):
        body = self._body(allow_list=True)
        if isinstance(body, list):
            if not body:
                raise ValueError("D1 batch must contain at least one statement")
            if len(body) > D1_MAX_BATCH:
                raise ValueError(
                    f"D1 batch supports at most {D1_MAX_BATCH} statements"
                )
            pages = [self._d1_page(item) for item in body]
            self._send(
                200,
                {
                    "success": True,
                    "errors": [],
                    "messages": [],
                    "result": pages,
                },
            )
            return
        self._send(
            200,
            {
                "success": True,
                "errors": [],
                "messages": [],
                "result": [self._d1_page(body)],
            },
        )

    def _d1_page(self, body) -> dict:
        api = self.server.api
        if not isinstance(body, dict):
            raise ValueError("D1 batch entries must be objects")
        sql = body.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("sql must be a non-empty string")
        params = body.get("params")
        if params is not None:
            if not isinstance(params, list):
                raise ValueError("params must be an array")
            if any(isinstance(value, (dict, list)) for value in params):
                raise ValueError("params must contain JSON scalars")
        max_rows = body.get("max_rows")
        if max_rows is None:
            max_rows = MAX_LIMIT
        if (
            not isinstance(max_rows, int)
            or isinstance(max_rows, bool)
            or max_rows < 0
            or max_rows > MAX_LIMIT
        ):
            raise ValueError(
                f"max_rows must be an integer between 0 and {MAX_LIMIT}"
            )
        engine = api.d1_engine
        statement = parse(sql, engine.dialect)
        if isinstance(statement, (TransactionStatement, SavepointStatement)):
            raise ValueError("transactions are not supported on the D1 endpoint")
        if isinstance(statement, D1_UNSUPPORTED_STATEMENTS):
            raise ValueError(
                f"{type(statement).__name__} is not supported on the D1 endpoint"
            )
        if not isinstance(statement, D1_WRITE_STATEMENTS + D1_READ_STATEMENTS):
            raise ValueError(
                f"{type(statement).__name__} is not supported on the D1 endpoint"
            )
        writes = isinstance(statement, D1_WRITE_STATEMENTS)
        if writes:
            self._writable()
        started = time.perf_counter()
        if writes:
            with api.write_lock():
                result = engine.execute(sql, params, max_rows)
                last_insert = engine.last_insert_rowid
                changes = engine.changes
        else:
            with api.read_lock():
                result = engine.execute(sql, params, max_rows)
            last_insert = 0
            changes = 0
        elapsed = time.perf_counter() - started
        ddl = isinstance(statement, (CreateTableStatement, DropTableStatement))
        changed_db = writes and (changes > 0 or ddl)
        last_row_id = (
            last_insert
            if isinstance(statement, InsertStatement) and changes > 0
            else 0
        )
        columns = [column.name for column in result.columns]
        rows = [
            {name: jsonable(value) for name, value in zip(columns, row)}
            for row in result.rows
        ]
        return {
            "success": True,
            "results": rows,
            "meta": {
                "changed_db": changed_db,
                "changes": changes,
                "duration": elapsed,
                "last_row_id": jsonable(last_row_id),
                "rows_read": 0 if writes else len(rows),
                "rows_written": changes if writes else 0,
                "size_after": database_bytes(api.db),
                "timings": {"sql_duration_ms": elapsed * 1000.0},
            },
        }

    def _d1_error(self, status: int, message: str, code: str):
        self._send(
            status,
            {
                "success": False,
                "errors": [{"code": code, "message": message}],
                "messages": [],
                "result": None,
            },
        )


class D1Connector:
    id = "d1_http"
    version = 1
    default_adapter = "sqlite"
    default_port = 0
    spec = ConnectorSpec(
        id,
        version,
        default_adapter,
        "http",
        default_port,
        "Cloudflare D1-compatible JSON /query and /execute routes",
    )

    def health(self) -> dict:
        return {
            "enabled": True,
            "dialect": "sqlite",
            "endpoints": ["/query", "/execute"],
        }

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        from ...http_api import HttpApiServer

        return HttpApiServer(engine.db, engine=engine, host=host, port=port, **options)
