"""JSON HTTP API over the SQL engine and one Mycelium database.

This is the stage-2 HTTP surface from the SQL decision record. It reuses
``Engine``, ``Catalog``, ``SearchBudget``, and the same result objects as the
PostgreSQL wire server, so the surfaces share one query implementation. The
D1-style ``/query`` and ``/execute`` endpoints use the same engine with the
SQLite dialect and return the D1 JSON envelope, and the read-only
``/rest/v1/{table}`` endpoint uses PostgREST-style query parameters.

The server uses standard-library HTTP, serves one database, accepts JSON,
and supports an optional bearer token or scoped API keys (read, write, admin).
The ``/v1/collections/{name}`` routes check the name against the SQL catalog
and then use the served database; SQLite schemas can hold multiple tables for
SQL queries. There is no other authentication layer. Put it behind a trusted proxy or bind
it to localhost.
"""

from __future__ import annotations

import hmac
import json
import math
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from mycelium import __version__
from mycelium.db import MyceliumDB
from mycelium.search_budget import BudgetedSearch, SearchBudget, SearchExplain
from mycelium.search_calibration import SearchCalibration
from mycelium.store.kv import Match

from ..adapters.sql.catalog import Catalog
from .sql.d1_http import D1Connector, D1Mixin, MAX_LIMIT
from .values import jsonable as _jsonable
from ..adapters.sql.executor import Engine, SQLError, TABLE_SEPARATOR
from ..adapters.sql.parser import (
    AlterTableStatement,
    AttachStatement,
    CreateIndexStatement,
    CreateTableStatement,
    CreateTriggerStatement,
    CreateViewStatement,
    DeleteStatement,
    DetachStatement,
    DropIndexStatement,
    DropTableStatement,
    DropTriggerStatement,
    DropViewStatement,
    InsertStatement,
    PragmaStatement,
    SavepointStatement,
    TransactionStatement,
    TruncateStatement,
    UpdateStatement,
    parse,
)

_SQL_WRITE_STATEMENTS = (
    InsertStatement,
    UpdateStatement,
    DeleteStatement,
    CreateTableStatement,
    DropTableStatement,
    AlterTableStatement,
    CreateIndexStatement,
    DropIndexStatement,
    TruncateStatement,
    CreateViewStatement,
    DropViewStatement,
    CreateTriggerStatement,
    DropTriggerStatement,
)

MAX_BODY = 1_048_576
DRAIN_TIMEOUT = 1.0
_DRAIN_CHUNK = 65_536

D1_CONNECTOR = D1Connector()


@dataclass(frozen=True)
class HttpRoute:
    """One HTTP route: method, path pattern, action, and request fields."""

    method: str
    path: str
    action: str
    body_fields: tuple[str, ...] = ()
    query_fields: tuple[str, ...] = ()
    item_fields: tuple[str, ...] = ()


SQL_BODY_FIELDS = ("sql", "params", "max_rows")
REST_QUERY_FIELDS = ("select", "order", "limit", "offset", "apikey")

HTTP_ROUTES = (
    HttpRoute("GET", "/health", "health"),
    HttpRoute("GET", "/", "health"),
    HttpRoute("GET", "/v1/metrics", "metrics"),
    HttpRoute("GET", "/v1/tables", "tables"),
    HttpRoute("GET", "/rest/v1/{table}", "rest", query_fields=REST_QUERY_FIELDS),
    HttpRoute("POST", "/v1/query", "query", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/query", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/execute", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/d1/query", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/d1/execute", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/v1/d1/query", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute("POST", "/v1/d1/execute", "d1", body_fields=SQL_BODY_FIELDS),
    HttpRoute(
        "POST",
        "/v1/collections/{name}/search",
        "search",
        body_fields=("vector", "k", "where", "budget", "source"),
    ),
    HttpRoute(
        "POST",
        "/v1/collections/{name}/search-batch",
        "search_batch",
        body_fields=("vectors", "k", "where"),
    ),
    HttpRoute("GET", "/v1/collections/{name}/stats", "stats"),
    HttpRoute(
        "GET",
        "/v1/collections/{name}/records",
        "records",
        query_fields=("limit", "after", "before", "prefix", "vectors"),
    ),
    HttpRoute("GET", "/v1/collections/{name}/records/{key}", "record"),
    HttpRoute(
        "PUT",
        "/v1/collections/{name}/records/{key}",
        "put",
        body_fields=("vector", "payload"),
    ),
    HttpRoute(
        "POST",
        "/v1/collections/{name}/records/{key}",
        "put",
        body_fields=("vector", "payload"),
    ),
    HttpRoute(
        "POST",
        "/v1/collections/{name}/records",
        "put_many",
        body_fields=("records",),
        item_fields=("key", "vector", "payload"),
    ),
    HttpRoute(
        "POST",
        "/v1/collections/{name}/transaction",
        "transaction",
        body_fields=("operations",),
        item_fields=("op", "key", "vector", "payload"),
    ),
    HttpRoute("DELETE", "/v1/collections/{name}/records/{key}", "delete"),
)


def _match_http_route(
    method: str, parts: list[str]
) -> tuple[HttpRoute | None, dict[str, str]]:
    """Return the route and path values for a method and decoded path."""
    for route in HTTP_ROUTES:
        pattern = [segment for segment in route.path.split("/") if segment]
        if len(pattern) != len(parts):
            continue
        values: dict[str, str] = {}
        for expected, actual in zip(pattern, parts):
            if expected.startswith("{") and expected.endswith("}"):
                values[expected[1:-1]] = actual
            elif expected != actual:
                break
        else:
            if route.method == method:
                return route, values
    return None, {}


class _Metrics:
    """Thread-safe per-process HTTP counters for the Prometheus endpoint."""

    def __init__(self):
        self.lock = threading.Lock()
        self.connections_total = 0
        self.active_connections = 0
        self.requests_total = 0
        self.in_flight = 0
        self.rejected_total = 0
        self.errors_total = 0
        self.duration_sum = 0.0
        self.status_counts: dict[str, int] = {}

    def connection_open(self):
        with self.lock:
            self.connections_total += 1
            self.active_connections += 1

    def connection_close(self):
        with self.lock:
            self.active_connections = max(0, self.active_connections - 1)

    def request_start(self):
        with self.lock:
            self.requests_total += 1
            self.in_flight += 1

    def request_finish(self, duration: float):
        with self.lock:
            self.in_flight = max(0, self.in_flight - 1)
            self.duration_sum += duration

    def rejected(self):
        with self.lock:
            self.rejected_total += 1

    def response(self, status: int):
        with self.lock:
            key = str(status)
            self.status_counts[key] = self.status_counts.get(key, 0) + 1
            if status >= 400:
                self.errors_total += 1

    def snapshot(self) -> dict:
        with self.lock:
            return {
                "connections_total": self.connections_total,
                "active_connections": self.active_connections,
                "requests_total": self.requests_total,
                "in_flight": self.in_flight,
                "rejected_total": self.rejected_total,
                "errors_total": self.errors_total,
                "duration_sum": self.duration_sum,
                "status_counts": dict(self.status_counts),
            }


def _index_health(store) -> dict | None:
    index = getattr(store, "_index", None)
    if index is None:
        return None
    return {
        "name": store.index_name,
        "nlist": getattr(index, "nlist", None),
        "nprobe": getattr(index, "nprobe", None),
        "candidates": getattr(index, "candidates", None),
    }


class HttpApiServer:
    def __init__(
        self,
        db: MyceliumDB,
        *,
        engine: Engine | None = None,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str | None = None,
        api_keys: dict[str, str] | None = None,
        cors: str = "*",
        max_body: int = MAX_BODY,
        max_concurrent: int | None = None,
        request_timeout: float | None = None,
        drain_timeout: float = DRAIN_TIMEOUT,
        worker_id: int | None = None,
        reuse_port: bool = False,
        calibration: SearchCalibration | dict | str | Path | None = None,
    ):
        if calibration is not None and not isinstance(calibration, SearchCalibration):
            calibration = SearchCalibration.from_receipt(calibration)
        if calibration is not None:
            stats = db.stats()
            calibration.validate_for(stats["index"], stats["dim"])
        self.db = db
        self.engine = engine or Engine(
            db, Catalog.from_store(db), calibration=calibration
        )
        if calibration is not None:
            self.engine.calibration = calibration
        self.d1_engine = (
            self.engine
            if self.engine.dialect.name == "sqlite"
            else Engine(
                db, self.engine.catalog, dialect="sqlite", calibration=calibration
            )
        )
        self.calibration = calibration
        self.token = token
        self.api_keys = dict(api_keys or {})
        self._auth_checks: list[tuple[bytes, str]] = []
        if token:
            self._auth_checks.append(
                (
                    f"Bearer {token}".encode("utf-8", "surrogateescape"),
                    "admin",
                )
            )
        for key, scope in self.api_keys.items():
            if scope not in {"read", "write", "admin"}:
                raise ValueError(f"unknown API key scope: {scope!r}")
            self._auth_checks.append(
                (
                    f"Bearer {key}".encode("utf-8", "surrogateescape"),
                    scope,
                )
            )
        self.cors = cors
        if (
            isinstance(max_body, bool)
            or not isinstance(max_body, int)
            or max_body < 0
        ):
            raise ValueError("max_body must be a non-negative integer")
        if max_concurrent is not None and (
            isinstance(max_concurrent, bool)
            or not isinstance(max_concurrent, int)
            or max_concurrent < 1
        ):
            raise ValueError("max_concurrent must be a positive integer or None")
        if request_timeout is not None and (
            isinstance(request_timeout, bool)
            or not isinstance(request_timeout, (int, float))
            or not math.isfinite(request_timeout)
            or request_timeout <= 0
        ):
            raise ValueError("request_timeout must be a positive number or None")
        if (
            isinstance(drain_timeout, bool)
            or not isinstance(drain_timeout, (int, float))
            or not math.isfinite(drain_timeout)
            or drain_timeout <= 0
        ):
            raise ValueError("drain_timeout must be a positive number")
        if worker_id is not None and (
            isinstance(worker_id, bool)
            or not isinstance(worker_id, int)
            or worker_id < 0
        ):
            raise ValueError("worker_id must be a non-negative integer or None")
        self.max_body = max_body
        self.max_concurrent = max_concurrent
        self.request_timeout = request_timeout
        self.drain_timeout = float(drain_timeout)
        self.worker_id = worker_id
        self.concurrent_reads = db.readonly
        self.metrics = _Metrics()
        self.semaphore = (
            threading.BoundedSemaphore(max_concurrent)
            if max_concurrent is not None
            else None
        )
        self.lock = threading.Lock()
        # A read-only server serves pure database reads concurrently, but its
        # Engine keeps per-statement state (correlated outer rows, CTE scope),
        # so two SQL requests still run one at a time.
        self.engine_lock = threading.RLock()
        server_class = (
            _ReusableThreadingHTTPServer if reuse_port else _ThreadingHTTPServer
        )
        self.server = server_class((host, port), _Handler)
        self.server.api = self
        self.server.daemon_threads = True
        self.thread = None
        self._stopped = False
        self._serving = False

    @contextmanager
    def read_lock(self):
        if self.concurrent_reads:
            yield
        else:
            with self.lock:
                yield

    @contextmanager
    def write_lock(self):
        with self.lock:
            yield

    @property
    def host(self) -> str:
        return self.server.server_address[0]

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def start(self) -> "HttpApiServer":
        if self.thread is None:
            self._stopped = False
            thread = threading.Thread(target=self._serve, daemon=True)
            self._serving = True
            try:
                thread.start()
            except Exception:
                self._serving = False
                raise
            self.thread = thread
        return self

    def _serve(self) -> None:
        try:
            self.server.serve_forever()
        finally:
            self._serving = False

    def serve_forever(self) -> None:
        self._serving = True
        try:
            self.server.serve_forever()
        finally:
            self._serving = False

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._serving or (self.thread is not None and self.thread.is_alive()):
            self.server.shutdown()
        self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None

    def __enter__(self) -> "HttpApiServer":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()


class _ThreadingHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128


class _ReusableThreadingHTTPServer(_ThreadingHTTPServer):
    allow_reuse_port = True


class _Handler(D1Mixin, BaseHTTPRequestHandler):
    server_version = "MyceliumHTTP/1"
    protocol_version = "HTTP/1.1"
    # Buffer the status line, headers, and body into one socket write. Without
    # this, HTTP/1.1 keep-alive payloads incur a delayed-ACK stall per request.
    wbufsize = 64 * 1024
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        api = self.server.api
        if api.request_timeout is not None:
            self.connection.settimeout(api.request_timeout)
        api.metrics.connection_open()

    def finish(self):
        try:
            super().finish()
        finally:
            self.server.api.metrics.connection_close()

    def log_message(self, format, *args):
        return

    def do_OPTIONS(self):
        if self._request_has_body():
            self._discard_unread_body()
            self.close_connection = True
        self._send(204, None)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def __getattr__(self, name):
        if name.startswith("do_"):
            return self._reject_method
        raise AttributeError(name)

    def _reject_method(self):
        if self._request_has_body():
            self._discard_unread_body()
        self.close_connection = True
        if self.command == "HEAD":
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.server.api.metrics.response(405)
            self.end_headers()
            return
        self._send(
            405,
            {"error": {"message": "method not allowed", "code": "405"}},
            headers={"Connection": "close"},
        )

    def _content_lengths(self) -> list[str]:
        return self.headers.get_all("Content-Length") or []

    def _transfer_encodings(self) -> list[str]:
        return self.headers.get_all("Transfer-Encoding") or []

    def _reject_transfer_encoding(self) -> None:
        te_headers = self._transfer_encodings()
        if not te_headers:
            return
        tokens = [
            part.strip().lower()
            for header in te_headers
            for part in header.split(",")
            if part.strip()
        ]
        # Refuse every Transfer-Encoding and close the connection. A
        # non-chunked coding such as "identity" would otherwise leave bytes
        # after the headers to be parsed as a second request.
        self.close_connection = True
        if "chunked" in tokens:
            raise ValueError("chunked request bodies are not supported")
        raise ValueError("unsupported Transfer-Encoding")

    def _discard_unread_body(self) -> None:
        """Read and drop a rejected request's body before the close.

        Closing a socket with unread received bytes sends an RST, which
        destroys the reply the peer is still reading (Windows reports
        `WinError 10053` instead of the 403). The length is validated, capped
        at `max_body`, and bounded by a short timeout so a caller that never
        finishes its upload cannot hold the thread.
        """
        lengths = self._content_lengths()
        if len(lengths) != 1:
            return
        raw = lengths[0].strip()
        if not (raw.isascii() and raw.isdigit()):
            return
        try:
            declared = int(raw)
        except ValueError:
            # A digit string over Python's conversion limit is not a length
            # this server can drain; closing the connection is enough.
            return
        api = self.server.api
        if declared <= 0 or declared > api.max_body:
            return
        try:
            self.connection.settimeout(api.drain_timeout)
        except OSError:
            return
        remaining = declared
        try:
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, _DRAIN_CHUNK))
                if not chunk:
                    return
                remaining -= len(chunk)
        except (OSError, ValueError):
            return

    def _request_has_body(self) -> bool:
        if self._transfer_encodings():
            return True
        lengths = self._content_lengths()
        if not lengths:
            return False
        if len(lengths) != 1:
            return True
        return lengths[0].strip() != "0"

    def _dispatch(self, method: str):
        api = self.server.api
        started = time.perf_counter()
        self._admission_held = False
        self._body_consumed = False
        self._body_present = self._request_has_body()
        api.metrics.request_start()
        try:
            if not self._authorized():
                return self._error(401, "unauthorized", "401")
            if api.semaphore is None:
                return self._dispatch_inner(method)
            if not api.semaphore.acquire(blocking=False):
                api.metrics.rejected()
                return self._error(
                    503, "server busy", "53300", retry_after="1"
                )
            self._admission_held = True
            try:
                return self._dispatch_inner(method)
            finally:
                self._release_admission()
        finally:
            if self._body_present and not self._body_consumed:
                self._discard_unread_body()
                self.close_connection = True
            api.metrics.request_finish(time.perf_counter() - started)

    def _dispatch_inner(self, method: str):
        try:
            self._reject_transfer_encoding()
            parsed = urlparse(self.path)
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query)
            route, params = _match_http_route(method, parts)
            if route is not None:
                return self._dispatch_route(route, params, query)
            if len(parts) >= 3 and parts[:2] == ["v1", "collections"]:
                if self._collection_table(parts[2]) is not None:
                    return self._error(405, "method not allowed", "405")
                return None
            return self._error(404, "not found", "404")
        except SQLError as error:
            self._error(400, str(error), error.code)
        except PermissionError as error:
            self._error(403, str(error), "42501")
        except TimeoutError:
            self.close_connection = True
            self._error(408, "request timeout", "57014")
        except (ValueError, TypeError, KeyError) as error:
            self._error(400, str(error), "22023")
        except OverflowError:
            self._error(400, "numeric value is out of range", "22003")
        except RecursionError:
            self._error(400, "request nesting is too deep", "54001")
        except MemoryError:
            self._error(400, "request is too large", "54000")
        except Exception as error:
            self._error(500, f"{type(error).__name__}: {error}", "XX000")

    def _rest(self, table_name: str, query: dict):
        try:
            return self._rest_inner(table_name, query)
        except SQLError as error:
            status = 404 if error.code == "42P01" else 400
            self._rest_error(status, str(error), error.code or "PGRST100")
        except (ValueError, TypeError, KeyError) as error:
            self._rest_error(400, str(error), "PGRST100")
        except OverflowError:
            self._rest_error(400, "numeric value is out of range", "PGRST100")

    def _rest_inner(self, table_name: str, query: dict):
        api = self.server.api
        engine = api.engine
        dialect = engine.adapter.dialect
        try:
            table = engine.catalog.table(table_name)
        except KeyError as error:
            raise SQLError(f"relation does not exist: {table_name}", "42P01") from error
        columns = {column.name.lower(): column.name for column in table.columns}
        selected = _rest_select(query, columns)
        filters = []
        params = []
        for key, values in query.items():
            name = key.lower()
            if name in _REST_RESERVED:
                continue
            if name not in columns:
                raise ValueError(f"unknown column: {key}")
            for value in values:
                filters.append(
                    self._rest_filter(columns[name], value, dialect, params)
                )
        order = _rest_order(query, columns, dialect)
        limit = _rest_limit(query, "limit")
        offset = _rest_limit(query, "offset")
        sql = (
            f"SELECT {', '.join(_rest_quote(dialect, name) for name in selected)} "
            f"FROM {_rest_quote(dialect, table.name)}"
        )
        if filters:
            sql += " WHERE " + " AND ".join(filters)
        if order:
            sql += " ORDER BY " + ", ".join(order)
        if limit is not None:
            sql += f" LIMIT {limit}"
        if offset:
            sql += f" OFFSET {offset}"
        with api.read_lock():
            with api.engine_lock:
                result = engine.execute(sql, params)
        names = [column.name for column in result.columns]
        rows = [dict(zip(names, row)) for row in result.rows]
        self._send(200, rows)

    def _rest_filter(self, column: str, raw: str, dialect, params: list) -> str:
        value = raw.strip()
        negate = False
        if value.startswith("not."):
            negate = True
            value = value[4:]
        op, dot, operand = value.partition(".")
        if not dot:
            raise ValueError(f"invalid filter: {raw!r}")
        op = op.lower()
        quoted = _rest_quote(dialect, column)
        if op == "is":
            keyword = operand.strip().lower()
            if keyword not in {"null", "true", "false"}:
                raise ValueError(f"unsupported IS filter: {operand!r}")
            if keyword == "null":
                expression = f"{quoted} IS NULL"
            else:
                expression = f"{quoted} = {keyword.upper()}"
        elif op == "in":
            if not (operand.startswith("(") and operand.endswith(")")):
                raise ValueError(f"invalid IN filter: {raw!r}")
            items = _rest_split_list(operand[1:-1])
            if not items:
                raise ValueError("IN filter needs at least one value")
            marks = []
            for item in items:
                params.append(item)
                marks.append(_rest_placeholder(dialect, len(params)))
            expression = f"{quoted} IN ({', '.join(marks)})"
        else:
            sqlop = _REST_FILTER_OPS.get(op)
            if sqlop is None:
                raise ValueError(f"unsupported filter operator: {op!r}")
            params.append(operand)
            expression = (
                f"{quoted} {sqlop} {_rest_placeholder(dialect, len(params))}"
            )
        return f"NOT ({expression})" if negate else expression

    def _rest_error(self, status: int, message: str, code: str):
        self._send(
            status,
            {"code": code, "details": None, "hint": None, "message": message},
        )

    def _authorized(self) -> bool:
        checks = self.server.api._auth_checks
        if not checks:
            self.scope = "admin"
            return True
        supplied = self.headers.get("Authorization", "").encode(
            "utf-8", "surrogateescape"
        )
        for expected, scope in checks:
            if hmac.compare_digest(supplied, expected):
                self.scope = scope
                return True
        return False

    def _health(self):
        api = self.server.api
        with api.read_lock():
            payload = {
                "ok": True,
                "name": "mycelium-http",
                "version": __version__,
                "count": len(api.db),
                "dim": api.db.dim,
                "readonly": api.db.readonly,
                "portable": bool(getattr(api.db, "portable", False)),
                "concurrent_reads": api.concurrent_reads,
                "max_concurrent": api.max_concurrent,
                "request_timeout": api.request_timeout,
                "worker_id": api.worker_id,
                "index": _index_health(api.db.store),
                "d1": D1_CONNECTOR.health(),
                "calibration": (
                    None
                    if api.calibration is None
                    else {
                        "index": api.calibration.index,
                        "dim": api.calibration.dim,
                        "lane": api.calibration.lane,
                        "rows": len(api.calibration.rows),
                    }
                ),
                "scope": getattr(self, "scope", "admin"),
            }
        self._send(200, payload)

    def _tables(self):
        api = self.server.api
        with api.read_lock():
            tables = []
            for table in api.engine.catalog.tables.values():
                tables.append(
                    {
                        "name": table.name,
                        "key": table.key,
                        "vector": table.vector,
                        "dim": table.dim,
                        "metric": table.metric,
                        "columns": [
                            {
                                "name": column.name,
                                "type": column.data_type,
                                "declared_type": column.declared_type,
                                "nullable": column.nullable,
                            }
                            for column in table.columns
                        ],
                    }
                )
        self._send(200, {"tables": tables})

    def _query(self):
        body = self._body()
        sql = body.get("sql")
        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("sql must be a non-empty string")
        params = body.get("params")
        if params is not None and not isinstance(params, list):
            raise ValueError("params must be an array")
        max_rows = body.get("max_rows")
        if max_rows is None:
            max_rows = MAX_LIMIT
        if max_rows is not None and (
            not isinstance(max_rows, int)
            or isinstance(max_rows, bool)
            or max_rows < 0
            or max_rows > MAX_LIMIT
        ):
            raise ValueError(
                f"max_rows must be an integer between 0 and {MAX_LIMIT}"
            )
        statement = parse(sql, self.server.api.engine.adapter)
        if isinstance(statement, (TransactionStatement, SavepointStatement)):
            raise ValueError(
                "transactions are not supported on the HTTP query endpoint"
            )
        if isinstance(statement, (AttachStatement, DetachStatement)):
            raise ValueError(
                "ATTACH is not supported on the HTTP query endpoint"
            )
        writes = isinstance(statement, _SQL_WRITE_STATEMENTS) or (
            isinstance(statement, PragmaStatement) and statement.setter
        )
        if writes:
            self._writable()
        lock = (
            self.server.api.write_lock()
            if writes
            else self.server.api.read_lock()
        )
        with lock:
            with self.server.api.engine_lock:
                result = self.server.api.engine.execute(sql, params, max_rows)
        self._send(
            200,
            {
                "columns": [
                    {"name": column.name, "oid": column.oid, "size": column.size}
                    for column in result.columns
                ],
                "rows": [list(row) for row in result.rows],
                "tag": result.tag,
            },
        )

    def _collection_table(self, name: str):
        try:
            return self.server.api.engine.catalog.table(name)
        except KeyError:
            self._error(404, f"collection not found: {name}", "42P01")
            return None

    def _dispatch_route(
        self, route: HttpRoute, params: dict[str, str], query: dict
    ):
        action = route.action
        if action == "health":
            return self._health()
        if action == "metrics":
            return self._metrics()
        if action == "tables":
            return self._tables()
        if action == "rest":
            return self._rest(params["table"], query)
        if action == "query":
            return self._query()
        if action == "d1":
            return self._d1(route.path.rsplit("/", 1)[-1])
        table = self._collection_table(params["name"])
        if table is None:
            return None
        if action == "search":
            return self._search(table)
        if action == "search_batch":
            return self._search_batch(table)
        if action == "records":
            return self._records(table, query)
        if action == "put_many":
            return self._put_many(table)
        if action == "transaction":
            return self._transaction(table)
        if action == "stats":
            api = self.server.api
            with api.read_lock():
                stats = dict(api.db.stats())
                stats["count"] = self._collection_count(table)
            return self._send(200, stats)
        if action == "record":
            return self._record(table, params["key"])
        if action == "put":
            return self._put(table, params["key"])
        if action == "delete":
            return self._delete(table, params["key"])
        raise RuntimeError(f"unknown HTTP route action: {action}")

    def _storage_key(self, table, key) -> str:
        """Return the storage key for one visible collection record."""
        if not isinstance(key, str):
            raise ValueError("key must be a string")
        if TABLE_SEPARATOR in key:
            raise ValueError("key contains the reserved table separator")
        return f"{table.prefix}{key}"

    def _display_key(self, table, key: str) -> str:
        if table.prefix and key.startswith(table.prefix):
            return key[len(table.prefix) :]
        return key

    def _table_key_visible(self, table, key: str) -> bool:
        if table.prefix:
            return key.startswith(table.prefix)
        return TABLE_SEPARATOR not in key

    def _scoped_collection(self, table) -> bool:
        """True when the served database can hold more than one table scope."""
        return bool(table.prefix) or len(self.server.api.engine.catalog.tables) > 1

    def _collection_scan(
        self,
        table,
        *,
        prefix=None,
        after=None,
        before=None,
        limit: int = 100,
        include_vectors: bool = False,
        where=None,
    ):
        """Scan one collection, translating display keys to storage keys."""
        db = self.server.api.db
        scan = getattr(db, "_scan_ref_page", None) or db.scan
        if table.prefix:
            storage_prefix = table.prefix + (prefix or "")
            storage_after = (
                f"{table.prefix}{after}" if after is not None else None
            )
            storage_before = (
                f"{table.prefix}{before}" if before is not None else None
            )
            page = scan(
                prefix=storage_prefix or None,
                where=where,
                limit=limit,
                after=storage_after,
                before=storage_before,
                include_vectors=include_vectors,
            )
            items = [
                (
                    self._display_key(table, item.key),
                    item.key,
                    item.payload,
                    item.vector,
                )
                for item in page.items
            ]
            next_after = (
                self._display_key(table, page.next_after)
                if page.next_after is not None
                else None
            )
            return items, next_after, page.has_more

        # The default collection has no prefix, so rows for prefixed tables
        # share the same key space and must be filtered out page by page.
        cursor = after
        collected = []
        while True:
            page = scan(
                prefix=prefix or None,
                where=where,
                limit=limit,
                after=cursor,
                before=before,
                include_vectors=include_vectors,
            )
            for item in page.items:
                if TABLE_SEPARATOR in item.key:
                    continue
                collected.append(
                    (item.key, item.key, item.payload, item.vector)
                )
                if len(collected) > limit:
                    break
            if (
                len(collected) > limit
                or not page.has_more
                or page.next_after is None
            ):
                break
            cursor = page.next_after
        has_more = len(collected) > limit
        selected = collected[:limit]
        next_after = selected[-1][0] if has_more and selected else None
        return selected, next_after, has_more

    def _collection_count(self, table) -> int:
        db = self.server.api.db
        if table.prefix:
            return db.count(prefix=table.prefix)
        total = len(db)
        if not total or len(self.server.api.engine.catalog.tables) == 1:
            return total
        items, _, _ = self._collection_scan(table, limit=max(1, total))
        return len(items)

    def _scoped_records(self, table, where=None):
        total = len(self.server.api.db)
        if not total:
            return []
        items, _, _ = self._collection_scan(
            table,
            where=where,
            limit=total,
            include_vectors=False,
        )
        return items

    def _scoped_search(self, table, vector, k, where, budget, source):
        if source not in (None, "vectors", "codes"):
            raise ValueError("source must be 'vectors', 'codes', or None")
        budget_obj = (
            SearchBudget.from_dict(budget) if budget is not None else SearchBudget()
        )
        started = time.perf_counter()
        records = self._scoped_records(table, where=where)
        storage_keys = [record[1] for record in records]
        nearest = getattr(
            self.server.api.db.store, "_nearest_refs",
            self.server.api.db.store.nearest,
        )
        raw = (
            nearest(vector, k=k, keys=storage_keys)
            if storage_keys
            else []
        )
        matches = tuple(
            Match(
                self._display_key(table, match.key),
                float(match.distance),
                match.payload,
            )
            for match in raw
        )
        latency_ms = (time.perf_counter() - started) * 1000.0
        candidates = len(records)
        budget_met = (
            (
                budget_obj.latency_budget_ms is None
                or latency_ms <= budget_obj.latency_budget_ms
            )
            and (budget_obj.bytes_budget is None or budget_obj.bytes_budget >= 0)
            and (
                budget_obj.max_candidates is None
                or candidates <= budget_obj.max_candidates
            )
        )
        explain = SearchExplain(
            lane=None,
            index="flat",
            source=source or "vectors",
            candidates=candidates,
            nprobe=None,
            shards=1,
            bytes_read=0,
            bytes_estimated=False,
            latency_ms=latency_ms,
            recall_target=budget_obj.recall_target,
            estimated_recall=(
                1.0 if budget_obj.recall_target is not None else None
            ),
            recall_target_met=(
                True if budget_obj.recall_target is not None else None
            ),
            budget_met=budget_met,
            fallback="collection_scan",
        )
        return BudgetedSearch(matches, explain)

    def _search(self, table):
        body = self._body()
        vector = body.get("vector")
        if not isinstance(vector, list):
            raise ValueError("vector must be an array")
        k = body.get("k", 10)
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0 or k > MAX_LIMIT:
            raise ValueError(f"k must be between 1 and {MAX_LIMIT}")
        where = body.get("where")
        if where is not None and not isinstance(where, dict):
            raise ValueError("where must be an object")
        budget = body.get("budget")
        if budget is not None and not isinstance(budget, dict):
            raise ValueError("budget must be an object")
        source = body.get("source")
        with self.server.api.read_lock():
            if self._scoped_collection(table):
                result = self._scoped_search(
                    table, vector, k, where, budget, source
                )
            else:
                search = getattr(
                    self.server.api.db,
                    "_search_with_budget_refs",
                    self.server.api.db.search_with_budget,
                )
                result = search(
                    vector,
                    k=k,
                    where=where,
                    budget=budget,
                    source=source,
                    calibration=self.server.api.calibration,
                )
        self._send(
            200,
            {
                "matches": [
                    {
                        "key": match.key,
                        "distance": float(match.distance),
                        "payload": match.payload,
                    }
                    for match in result.matches
                ],
                "explain": result.explain.to_dict(),
            },
        )

    def _search_batch(self, table):
        body = self._body()
        vectors = body.get("vectors")
        if not isinstance(vectors, list) or not vectors:
            raise ValueError("vectors must be a non-empty array")
        if len(vectors) > 64:
            raise ValueError("at most 64 vectors are allowed per batch")
        if any(not isinstance(vector, list) for vector in vectors):
            raise ValueError("each vector must be an array")
        k = body.get("k", 10)
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0 or k > MAX_LIMIT:
            raise ValueError(f"k must be between 1 and {MAX_LIMIT}")
        where = body.get("where")
        if where is not None and not isinstance(where, dict):
            raise ValueError("where must be an object")
        with self.server.api.read_lock():
            if self._scoped_collection(table):
                records = self._scoped_records(table, where=where)
                keys = [record[1] for record in records]
                batch_keys = getattr(
                    self.server.api.db.store,
                    "_nearest_batch_keys_refs",
                    self.server.api.db.store.nearest_batch_keys,
                )
                raw = (
                    batch_keys(vectors, k=k, keys=keys)
                    if keys
                    else [[] for _ in vectors]
                )
                results = [
                    [
                        Match(
                            self._display_key(table, match.key),
                            float(match.distance),
                            match.payload,
                        )
                        for match in matches
                    ]
                    for matches in raw
                ]
            else:
                search_batch = getattr(
                    self.server.api.db,
                    "_search_batch_refs",
                    self.server.api.db.search_batch,
                )
                results = search_batch(vectors, k=k, where=where)

        self._send(
            200,
            {
                "results": [
                    [
                        {
                            "key": match.key,
                            "distance": float(match.distance),
                            "payload": match.payload,
                        }
                        for match in matches
                    ]
                    for matches in results
                ]
            },
        )

    def _records(self, table, query):
        limit = _int_param(query, "limit", 100)
        if limit <= 0 or limit > MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
        after = _str_param(query, "after")
        before = _str_param(query, "before")
        prefix = _str_param(query, "prefix")
        include_vectors = _bool_param(query, "vectors", False)
        with self.server.api.read_lock():
            items, next_after, has_more = self._collection_scan(
                table,
                prefix=prefix,
                limit=limit,
                after=after,
                before=before,
                include_vectors=include_vectors,
            )
        self._send(
            200,
            {
                "records": [
                    {
                        "key": display_key,
                        "payload": payload,
                        **(
                            {"vector": vector}
                            if include_vectors and vector is not None
                            else {}
                        ),
                    }
                    for display_key, _, payload, vector in items
                ],
                "next_after": next_after,
                "has_more": has_more,
            },
        )

    def _record(self, table, key):
        storage_key = self._storage_key(table, key)
        try:
            with self.server.api.read_lock():
                vector, payload = self.server.api.db.get(storage_key)
        except KeyError:
            return self._error(404, f"record not found: {key}", "02000")
        self._send(
            200,
            {"key": key, "vector": _jsonable(vector), "payload": payload},
        )

    def _put(self, table, key):
        self._writable()
        body = self._body()
        vector = body.get("vector")
        if not isinstance(vector, list):
            raise ValueError("vector must be an array")
        payload = body.get("payload")
        storage_key = self._storage_key(table, key)
        with self.server.api.write_lock():
            self.server.api.db.put(storage_key, vector, payload)
        self._send(200, {"key": key, "written": True})

    def _put_many(self, table):
        self._writable()
        body = self._body()
        records = body.get("records") if isinstance(body, dict) else None
        if not isinstance(records, list):
            raise ValueError("records must be an array")
        if len(records) > MAX_LIMIT:
            raise ValueError(f"at most {MAX_LIMIT} records are allowed")
        keys = []
        storage_keys = []
        vectors = []
        payloads = []
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("key"), str):
                raise ValueError("each record needs a string key")
            if not isinstance(record.get("vector"), list):
                raise ValueError("each record needs a vector array")
            keys.append(record["key"])
            storage_keys.append(self._storage_key(table, record["key"]))
            vectors.append(record["vector"])
            payloads.append(record.get("payload"))
        with self.server.api.write_lock():
            self.server.api.db.put_many(storage_keys, vectors, payloads)
        self._send(200, {"written": len(keys)})

    def _metrics(self):
        api = self.server.api
        with api.read_lock():
            db = api.db
            stats = db.stats()
            metrics = api.metrics.snapshot()
            wal = stats.get("wal") or {}
            wal_path = Path(wal["path"]) if wal.get("path") else None
            wal_bytes = wal_path.stat().st_size if wal_path and wal_path.exists() else 0
            snapshot = Path(db.path)
            snapshot_bytes = snapshot.stat().st_size if snapshot.exists() else 0
            records = len(db)
            dimension = db.dim
            readonly = db.readonly
            fit_generation = stats.get("fit_generation") or 0
        lines = [
            "# HELP mycelium_records Number of records.",
            "# TYPE mycelium_records gauge",
            f"mycelium_records {records}",
            "# HELP mycelium_dim Vector dimension.",
            "# TYPE mycelium_dim gauge",
            f"mycelium_dim {dimension}",
            "# HELP mycelium_readonly Whether the database is read-only.",
            "# TYPE mycelium_readonly gauge",
            f"mycelium_readonly {1 if readonly else 0}",
            "# HELP mycelium_snapshot_bytes Snapshot file size.",
            "# TYPE mycelium_snapshot_bytes gauge",
            f"mycelium_snapshot_bytes {snapshot_bytes}",
            "# HELP mycelium_wal_bytes Pending WAL size.",
            "# TYPE mycelium_wal_bytes gauge",
            f"mycelium_wal_bytes {wal_bytes}",
            "# HELP mycelium_fit_generation Codec fit generation.",
            "# TYPE mycelium_fit_generation gauge",
            f"mycelium_fit_generation {fit_generation}",
            "# HELP mycelium_http_worker_id Replica worker id, or -1 for a single server.",
            "# TYPE mycelium_http_worker_id gauge",
            f"mycelium_http_worker_id {api.worker_id if api.worker_id is not None else -1}",
            "# HELP mycelium_http_connections_total Accepted connections.",
            "# TYPE mycelium_http_connections_total counter",
            f"mycelium_http_connections_total {metrics['connections_total']}",
            "# HELP mycelium_http_connections_active Open connections.",
            "# TYPE mycelium_http_connections_active gauge",
            f"mycelium_http_connections_active {metrics['active_connections']}",
            "# HELP mycelium_http_requests_total HTTP requests started.",
            "# TYPE mycelium_http_requests_total counter",
            f"mycelium_http_requests_total {metrics['requests_total']}",
            "# HELP mycelium_http_requests_in_flight HTTP requests currently running.",
            "# TYPE mycelium_http_requests_in_flight gauge",
            f"mycelium_http_requests_in_flight {metrics['in_flight']}",
            "# HELP mycelium_http_admission_queue_depth Requests waiting for an admission slot.",
            "# TYPE mycelium_http_admission_queue_depth gauge",
            "mycelium_http_admission_queue_depth 0",
            "# HELP mycelium_http_admission_rejections_total Requests rejected by admission control.",
            "# TYPE mycelium_http_admission_rejections_total counter",
            f"mycelium_http_admission_rejections_total {metrics['rejected_total']}",
            "# HELP mycelium_http_errors_total HTTP responses with status >= 400.",
            "# TYPE mycelium_http_errors_total counter",
            f"mycelium_http_errors_total {metrics['errors_total']}",
            "# HELP mycelium_http_request_duration_seconds_sum Total request wall time.",
            "# TYPE mycelium_http_request_duration_seconds_sum counter",
            f"mycelium_http_request_duration_seconds_sum {metrics['duration_sum']:.6f}",
            "# HELP mycelium_http_request_duration_seconds_count Completed requests.",
            "# TYPE mycelium_http_request_duration_seconds_count counter",
            f"mycelium_http_request_duration_seconds_count {metrics['requests_total']}",
            "# HELP mycelium_http_concurrency_limit Admission limit, or 0 when unlimited.",
            "# TYPE mycelium_http_concurrency_limit gauge",
            f"mycelium_http_concurrency_limit {api.max_concurrent or 0}",
            "# HELP mycelium_http_responses_total HTTP responses by status.",
            "# TYPE mycelium_http_responses_total counter",
        ]
        for status, count in sorted(metrics["status_counts"].items()):
            lines.append(f'mycelium_http_responses_total{{status="{status}"}} {count}')
        self._send_text(200, "\n".join(lines) + "\n")

    def _transaction(self, table):
        self._writable()
        body = self._body()
        operations = body.get("operations")
        if not isinstance(operations, list):
            raise ValueError("operations must be an array")
        if len(operations) > MAX_LIMIT:
            raise ValueError(f"at most {MAX_LIMIT} operations are allowed")
        prepared = []
        for position, operation in enumerate(operations):
            if not isinstance(operation, dict):
                raise ValueError(f"operation {position} must be an object")
            name = operation.get("op")
            key = operation.get("key")
            if not isinstance(key, str):
                raise ValueError(f"operation {position} needs a string key")
            storage_key = self._storage_key(table, key)
            if name == "put":
                if not isinstance(operation.get("vector"), list):
                    raise ValueError(f"operation {position} needs a vector array")
                prepared.append(
                    {
                        "op": "put",
                        "key": storage_key,
                        "vector": operation["vector"],
                        "payload": operation.get("payload"),
                    }
                )
            elif name == "delete":
                prepared.append({"op": "delete", "key": storage_key})
            else:
                raise ValueError(f"operation {position} has unknown op: {name!r}")
        with self.server.api.write_lock():
            result = self.server.api.db.write_batch(prepared)
            count = self._collection_count(table)
        self._send(
            200,
            {
                "written": result.written,
                "deleted": result.deleted,
                "count": count,
            },
        )

    def _delete(self, table, key):
        self._writable()
        storage_key = self._storage_key(table, key)
        with self.server.api.write_lock():
            self.server.api.db.delete(storage_key)
        self._send(200, {"key": key, "deleted": True})

    def _writable(self):
        if getattr(self, "scope", "admin") not in ("write", "admin"):
            raise PermissionError("write scope required")
        if self.server.api.db.readonly:
            raise PermissionError("database is read-only")

    def _body(self, *, allow_list: bool = False):
        self._reject_transfer_encoding()
        lengths = self._content_lengths()
        if len(lengths) > 1:
            self.close_connection = True
            raise ValueError("multiple Content-Length headers are not allowed")
        raw_length = (lengths[0].strip() if lengths else "0") or "0"
        if raw_length.startswith("-") and raw_length[1:].isascii() and raw_length[1:].isdigit():
            self.close_connection = True
            raise ValueError("Content-Length must be non-negative")
        if not (raw_length.isascii() and raw_length.isdigit()):
            self.close_connection = True
            raise ValueError("Content-Length must be an integer")
        try:
            length = int(raw_length)
        except ValueError:
            self.close_connection = True
            raise ValueError("Content-Length is too large") from None
        if length > self.server.api.max_body:
            self.close_connection = True
            raise ValueError("request body is too large")
        if length == 0:
            self._body_consumed = True
            return {}
        raw = self.rfile.read(length)
        self._body_consumed = True
        if len(raw) != length:
            self.close_connection = True
            raise ValueError("truncated request body")
        try:
            data = json.loads(raw, parse_constant=_reject_constant)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON: {error.msg}") from error
        except RecursionError as error:
            raise ValueError("JSON nesting is too deep") from error
        if not isinstance(data, dict) and not (
            allow_list and isinstance(data, list)
        ):
            raise ValueError("request body must be an object")
        return data

    def _error(
        self,
        status: int,
        message: str,
        code: str,
        retry_after: str | None = None,
    ):
        headers = {"Retry-After": retry_after} if retry_after is not None else None
        self._send(
            status,
            {"error": {"message": message, "code": code}},
            headers=headers,
        )

    def _release_admission(self):
        if getattr(self, "_admission_held", False):
            self._admission_held = False
            self.server.api.semaphore.release()

    def _send_text(self, status: int, text: str):
        data = text.encode("utf-8")
        self._release_admission()
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", self.server.api.cors)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()
        self.server.api.metrics.response(status)
        self.wfile.write(data)

    def _send(self, status: int, payload, headers: dict | None = None):
        if payload is None:
            body = b""
        else:
            try:
                body = json.dumps(
                    payload,
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode("utf-8")
            except (TypeError, ValueError):
                body = json.dumps(
                    _jsonable(payload),
                    sort_keys=True,
                    separators=(",", ":"),
                    allow_nan=False,
                ).encode("utf-8")
        self._release_admission()
        self.send_response(status)
        if self.server.api.cors:
            self.send_header("Access-Control-Allow-Origin", self.server.api.cors)
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        sent = set()
        for name, value in (headers or {}).items():
            self.send_header(name, value)
            sent.add(name.lower())
        if self.close_connection and "connection" not in sent:
            self.send_header("Connection", "close")
        self.end_headers()
        self.server.api.metrics.response(status)
        if body:
            self.wfile.write(body)


def _reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


_REST_FILTER_OPS = {
    "eq": "=",
    "neq": "<>",
    "gt": ">",
    "gte": ">=",
    "lt": "<",
    "lte": "<=",
    "like": "LIKE",
    "ilike": "ILIKE",
}
_REST_RESERVED = {"select", "order", "limit", "offset", "apikey"}


def _rest_quote(dialect, name: str) -> str:
    quote = dialect.identifier_quotes[0]
    return quote + name.replace(quote, quote * 2) + quote


def _rest_placeholder(dialect, index: int) -> str:
    return "?" if dialect.question_params else f"${index}"


def _rest_split_list(value: str) -> list[str]:
    items = []
    buffer = []
    quote = None
    escaped = False
    for char in value:
        if escaped:
            buffer.append(char)
            escaped = False
        elif quote is not None:
            if char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            else:
                buffer.append(char)
        elif char in {"'", '"'}:
            quote = char
        elif char == ",":
            items.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    if quote is not None:
        raise ValueError("unterminated quoted value in filter")
    items.append("".join(buffer).strip())
    return [item for item in items if item != ""]


def _rest_select(query: dict, columns: dict[str, str]) -> list[str]:
    raw = _str_param(query, "select")
    if raw is None or raw.strip() == "*":
        return list(columns.values())
    names = []
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        if name == "*":
            return list(columns.values())
        key = name.lower()
        if key not in columns:
            raise ValueError(f"unknown column: {name}")
        names.append(columns[key])
    if not names:
        raise ValueError("select needs at least one column")
    if len(set(names)) != len(names):
        raise ValueError("select contains duplicate columns")
    return names


def _rest_order(query: dict, columns: dict[str, str], dialect) -> list[str]:
    raw = _str_param(query, "order")
    if raw is None:
        return []
    order = []
    for part in raw.split(","):
        bits = [bit.strip() for bit in part.split(".")]
        if not bits or not bits[0]:
            raise ValueError("order needs a column")
        key = bits[0].lower()
        if key not in columns:
            raise ValueError(f"unknown column: {bits[0]}")
        direction = bits[1].lower() if len(bits) == 2 else "asc"
        if len(bits) > 2 or direction not in {"asc", "desc"}:
            raise ValueError(f"invalid order: {part!r}")
        order.append(f"{_rest_quote(dialect, columns[key])} {direction.upper()}")
    return order


def _rest_limit(query: dict, name: str) -> int | None:
    raw = _str_param(query, name)
    if raw is None:
        return None if name == "limit" else 0
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    if name == "limit" and value > MAX_LIMIT:
        raise ValueError(f"limit must be at most {MAX_LIMIT}")
    return value


def _str_param(query, name):
    values = query.get(name)
    if not values:
        return None
    return values[-1]


def _int_param(query, name, default):
    value = _str_param(query, name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error


def _bool_param(query, name, default):
    value = _str_param(query, name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean")
