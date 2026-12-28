"""Cloudflare D1-style JSON connector over the SQLite adapter."""

from __future__ import annotations

import time

from ...adapters.sql.executor import SQLError
from ...adapters.sql.parser import (
    AlterTableStatement,
    AttachStatement,
    CreateIndexStatement,
    CreateTableStatement,
    CreateTriggerStatement,
    CreateViewStatement,
    DeleteStatement,
    DetachStatement,
    DiscardStatement,
    DropTableStatement,
    DropTriggerStatement,
    DropViewStatement,
    ExplainStatement,
    InsertStatement,
    PragmaStatement,
    SavepointStatement,
    SelectStatement,
    SetStatement,
    ShowStatement,
    TransactionStatement,
    TruncateStatement,
    UpdateStatement,
    parse,
)
from ..base import Connector, ConnectorSpec
from ..values import database_bytes

MAX_LIMIT = 1000
D1_MAX_BATCH = 100
D1_DDL_STATEMENTS = (
    CreateTableStatement,
    DropTableStatement,
    CreateIndexStatement,
    AlterTableStatement,
    CreateViewStatement,
    DropViewStatement,
    CreateTriggerStatement,
    DropTriggerStatement,
    TruncateStatement,
)
D1_WRITE_STATEMENTS = (InsertStatement, UpdateStatement, DeleteStatement) + (
    D1_DDL_STATEMENTS
)
D1_READ_STATEMENTS = (SelectStatement, PragmaStatement)


def _d1_is_write(statement) -> bool:
    return isinstance(statement, D1_WRITE_STATEMENTS) or (
        isinstance(statement, PragmaStatement) and statement.setter
    )


D1_UNSUPPORTED_STATEMENTS = (
    AttachStatement,
    DetachStatement,
    ExplainStatement,
    ShowStatement,
    SetStatement,
    DiscardStatement,
)


class D1Mixin:
    """Route helpers mixed into ``mycelium_ext.connectors.http_api_server._Handler``."""

    def _d1(self, endpoint: str):
        try:
            return self._d1_inner(endpoint)
        except SQLError as error:
            self._d1_error(400, str(error), error.code)
        except PermissionError as error:
            self._d1_error(403, str(error), "42501")
        except OverflowError:
            self._d1_error(400, "numeric value is out of range", "22003")
        except RecursionError:
            self._d1_error(400, "request nesting is too deep", "54001")
        except MemoryError:
            self._d1_error(400, "request is too large", "54000")
        except (ValueError, TypeError, KeyError) as error:
            self._d1_error(400, str(error), "22023")

    def _d1_inner(self, endpoint: str):
        body = self._body(allow_list=True)
        if isinstance(body, list):
            return self._d1_batch(body)
        prepared = self._d1_prepare(body)
        api = self.server.api
        writes = _d1_is_write(prepared[0])
        if writes:
            self._writable()
        lock = api.write_lock() if writes else api.read_lock()
        with lock:
            with api.engine_lock:
                page = self._d1_execute(api.d1_engine, prepared)
        self._send(
            200,
            {
                "success": True,
                "errors": [],
                "messages": [],
                "result": [page],
            },
        )

    def _d1_batch(self, body: list):
        if not body:
            raise ValueError("D1 batch must contain at least one statement")
        if len(body) > D1_MAX_BATCH:
            raise ValueError(
                f"D1 batch supports at most {D1_MAX_BATCH} statements"
            )
        prepared = [self._d1_prepare(item) for item in body]
        if any(
            isinstance(item[0], D1_DDL_STATEMENTS) for item in prepared
        ):
            raise ValueError("DDL is not supported in a D1 batch")
        api = self.server.api
        writes = any(_d1_is_write(item[0]) for item in prepared)
        if writes:
            self._writable()
        engine = api.d1_engine.fork()
        lock = api.write_lock() if writes else api.read_lock()
        with lock:
            try:
                engine.execute("BEGIN")
                try:
                    pages = [
                        self._d1_execute(engine, item) for item in prepared
                    ]
                    engine.execute("COMMIT")
                except Exception:
                    engine.close_transaction()
                    raise
            finally:
                engine.close()
        self._send(
            200,
            {
                "success": True,
                "errors": [],
                "messages": [],
                "result": pages,
            },
        )

    def _d1_prepare(self, body):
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
        statement = parse(sql, self.server.api.d1_engine.adapter)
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
        return statement, params, max_rows, sql

    def _d1_execute(self, engine, prepared) -> dict:
        api = self.server.api
        statement, params, max_rows, sql = prepared
        writes = _d1_is_write(statement)
        pragma_write = isinstance(statement, PragmaStatement) and statement.setter
        started = time.perf_counter()
        result = engine.execute(sql, params, max_rows)
        last_insert = engine.last_insert_rowid if writes else 0
        changes = engine.changes if writes else 0
        elapsed = time.perf_counter() - started
        ddl = isinstance(statement, D1_DDL_STATEMENTS)
        changed_db = writes and (changes > 0 or ddl or pragma_write)
        last_row_id = (
            last_insert
            if isinstance(statement, InsertStatement) and changes > 0
            else 0
        )
        columns = [column.name for column in result.columns]
        rows = [
            {name: value for name, value in zip(columns, row)}
            for row in result.rows
        ]
        return {
            "success": True,
            "results": rows,
            "meta": {
                "changed_db": changed_db,
                "changes": changes,
                "duration": elapsed,
                "last_row_id": last_row_id,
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


class D1Connector(Connector):
    spec = ConnectorSpec(
        "sql.d1_http",
        1,
        "sql",
        "http",
        None,
        "sql.sqlite",
        "Cloudflare D1-compatible JSON /query and /execute routes",
    )

    def health(self) -> dict:
        return {
            "enabled": True,
            "dialect": "sqlite",
            "endpoints": ["/query", "/execute"],
        }

    def create_server(self, engine, host: str = "127.0.0.1", port: int = 0, **options):
        from ..http_api_server import HttpApiServer

        return HttpApiServer(engine.db, engine=engine, host=host, port=port, **options)
