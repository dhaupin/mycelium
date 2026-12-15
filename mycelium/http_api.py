"""Minimal JSON HTTP API over the SQL engine and one Mycelium collection.

This is the stage-2 HTTP surface described in the SQL decision record. It
reuses ``Engine``, ``Catalog``, ``SearchBudget``, and the same result objects as
the PostgreSQL wire server, so the two surfaces cannot drift into separate
query implementations. The D1-style ``/query`` and ``/execute`` endpoints use
the same engine with the SQLite dialect and return the D1 JSON envelope.

The server is intentionally small: standard-library HTTP, one collection, JSON
only, optional bearer token, and no authentication beyond that token. Put it
behind a trusted proxy or bind it to localhost.
"""

from __future__ import annotations

import hmac
import json
import math
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from . import __version__
from .db import MyceliumDB
from pathlib import Path
from .search_calibration import SearchCalibration

from .sql.catalog import Catalog
from .sql.executor import Engine, SQLError
from .sql.parser import (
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

MAX_BODY = 1_048_576
MAX_LIMIT = 1000

D1_WRITE_STATEMENTS = (
    InsertStatement,
    UpdateStatement,
    DeleteStatement,
    CreateTableStatement,
    DropTableStatement,
)
D1_READ_STATEMENTS = (SelectStatement, PragmaStatement)
D1_MAX_BATCH = 100
D1_UNSUPPORTED_STATEMENTS = (
    ExplainStatement,
    ShowStatement,
    SetStatement,
    DiscardStatement,
)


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
        worker_id: int | None = None,
        reuse_port: bool = False,
        calibration: SearchCalibration | dict | str | Path | None = None,
    ):
        self.db = db
        self.engine = engine or Engine(db, Catalog.from_store(db))
        self.d1_engine = (
            self.engine
            if self.engine.dialect.name == "sqlite"
            else Engine(db, self.engine.catalog, dialect="sqlite")
        )
        if calibration is not None and not isinstance(calibration, SearchCalibration):
            calibration = SearchCalibration.from_receipt(calibration)
        if calibration is not None:
            stats = db.stats()
            calibration.validate_for(stats["index"], stats["dim"])
        self.calibration = calibration
        self.token = token
        self.api_keys = dict(api_keys or {})
        for scope in self.api_keys.values():
            if scope not in {"read", "write", "admin"}:
                raise ValueError(f"unknown API key scope: {scope!r}")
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
        if worker_id is not None and (
            isinstance(worker_id, bool)
            or not isinstance(worker_id, int)
            or worker_id < 0
        ):
            raise ValueError("worker_id must be a non-negative integer or None")
        self.max_body = max_body
        self.max_concurrent = max_concurrent
        self.request_timeout = request_timeout
        self.worker_id = worker_id
        self.concurrent_reads = db.readonly
        self.metrics = _Metrics()
        self.semaphore = (
            threading.BoundedSemaphore(max_concurrent)
            if max_concurrent is not None
            else None
        )
        self.lock = threading.Lock()
        server_class = (
            _ReusableThreadingHTTPServer if reuse_port else ThreadingHTTPServer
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


class _ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_port = True


class _Handler(BaseHTTPRequestHandler):
    server_version = "MyceliumHTTP/1"
    protocol_version = "HTTP/1.1"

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
        self._send(204, None)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _dispatch(self, method: str):
        api = self.server.api
        started = time.perf_counter()
        self._admission_held = False
        self._body_consumed = False
        self._body_present = bool(
            self.headers.get("Transfer-Encoding")
            or (self.headers.get("Content-Length", "0") or "0").strip() != "0"
        )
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
                self.close_connection = True
            api.metrics.request_finish(time.perf_counter() - started)

    def _dispatch_inner(self, method: str):
        try:
            parsed = urlparse(self.path)
            parts = [unquote(part) for part in parsed.path.split("/") if part]
            query = parse_qs(parsed.query)
            if method == "GET" and parts in ([], ["health"]):
                return self._health()
            if method == "GET" and parts == ["v1", "tables"]:
                return self._tables()
            if method == "GET" and parts == ["v1", "metrics"]:
                return self._metrics()
            if method == "POST" and parts == ["v1", "query"]:
                return self._query()
            if method == "POST" and parts in (
                ["query"],
                ["execute"],
                ["d1", "query"],
                ["d1", "execute"],
                ["v1", "d1", "query"],
                ["v1", "d1", "execute"],
            ):
                return self._d1(parts[-1])
            if len(parts) >= 3 and parts[:2] == ["v1", "collections"]:
                return self._collection(method, parts[2], parts[3:], query)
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
        except Exception as error:
            self._error(500, f"{type(error).__name__}: {error}", "XX000")

    def _authorized(self) -> bool:
        api = self.server.api
        if not api.token and not api.api_keys:
            self.scope = "admin"
            return True
        supplied = self.headers.get("Authorization", "").encode(
            "utf-8", "surrogateescape"
        )
        if api.token and hmac.compare_digest(
            supplied, f"Bearer {api.token}".encode("utf-8", "surrogateescape")
        ):
            self.scope = "admin"
            return True
        for token, scope in api.api_keys.items():
            if hmac.compare_digest(
                supplied, f"Bearer {token}".encode("utf-8", "surrogateescape")
            ):
                self.scope = scope
                return True
        return False

    def _health(self):
        api = self.server.api
        self._send(
            200,
            {
                "ok": True,
                "name": "mycelium-http",
                "version": __version__,
                "count": len(api.db),
                "dim": api.db.dim,
                "readonly": api.db.readonly,
                "concurrent_reads": api.concurrent_reads,
                "max_concurrent": api.max_concurrent,
                "request_timeout": api.request_timeout,
                "worker_id": api.worker_id,
                "index": _index_health(api.db.store),
                "d1": {
                    "enabled": True,
                    "dialect": "sqlite",
                    "endpoints": ["/query", "/execute"],
                },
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
            },
        )

    def _tables(self):
        tables = []
        for table in self.server.api.engine.catalog.tables.values():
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
        statement = parse(sql, self.server.api.engine.dialect)
        if isinstance(statement, (TransactionStatement, SavepointStatement)):
            raise ValueError(
                "transactions are not supported on the HTTP query endpoint"
            )
        if isinstance(statement, (InsertStatement, UpdateStatement, DeleteStatement)):
            self._writable()
        with self.server.api.read_lock():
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
            {name: _jsonable(value) for name, value in zip(columns, row)}
            for row in result.rows
        ]
        return {
            "success": True,
            "results": rows,
            "meta": {
                "changed_db": changed_db,
                "changes": changes,
                "duration": elapsed,
                "last_row_id": _jsonable(last_row_id),
                "rows_read": 0 if writes else len(rows),
                "rows_written": changes if writes else 0,
                "size_after": _database_bytes(api.db),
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

    def _collection(self, method: str, name: str, rest: list[str], query: dict):
        api = self.server.api
        try:
            table = api.engine.catalog.table(name)
        except KeyError:
            return self._error(404, f"collection not found: {name}", "42P01")
        if rest == ["search"] and method == "POST":
            return self._search(table)
        if rest == ["search-batch"] and method == "POST":
            return self._search_batch(table)
        if rest == ["records"] and method == "GET":
            return self._records(table, query)
        if rest == ["records"] and method == "POST":
            return self._put_many(table)
        if rest == ["transaction"] and method == "POST":
            return self._transaction()
        if rest == ["stats"] and method == "GET":
            return self._send(200, self.server.api.db.stats())
        if len(rest) == 2 and rest[0] == "records":
            if method == "GET":
                return self._record(table, rest[1])
            if method in ("PUT", "POST"):
                return self._put(table, rest[1])
            if method == "DELETE":
                return self._delete(table, rest[1])
        return self._error(405, "method not allowed", "405")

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
            result = self.server.api.db.search_with_budget(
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
            results = self.server.api.db.search_batch(
                vectors, k=k, where=where
            )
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
            page = self.server.api.db.scan(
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
                        "key": item.key,
                        "payload": item.payload,
                        **(
                            {"vector": item.vector}
                            if include_vectors and item.vector is not None
                            else {}
                        ),
                    }
                    for item in page.items
                ],
                "next_after": page.next_after,
                "has_more": page.has_more,
            },
        )

    def _record(self, table, key):
        try:
            with self.server.api.read_lock():
                vector, payload = self.server.api.db.get(key)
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
        with self.server.api.write_lock():
            self.server.api.db.put(key, vector, payload)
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
        vectors = []
        payloads = []
        for record in records:
            if not isinstance(record, dict) or not isinstance(record.get("key"), str):
                raise ValueError("each record needs a string key")
            if not isinstance(record.get("vector"), list):
                raise ValueError("each record needs a vector array")
            keys.append(record["key"])
            vectors.append(record["vector"])
            payloads.append(record.get("payload"))
        with self.server.api.write_lock():
            self.server.api.db.put_many(keys, vectors, payloads)
        self._send(200, {"written": len(keys)})

    def _metrics(self):
        api = self.server.api
        db = api.db
        stats = db.stats()
        metrics = api.metrics.snapshot()
        wal = stats.get("wal") or {}
        wal_path = Path(wal["path"]) if wal.get("path") else None
        wal_bytes = wal_path.stat().st_size if wal_path and wal_path.exists() else 0
        snapshot = Path(db.path)
        lines = [
            "# HELP mycelium_records Number of records.",
            "# TYPE mycelium_records gauge",
            f"mycelium_records {len(db)}",
            "# HELP mycelium_dim Vector dimension.",
            "# TYPE mycelium_dim gauge",
            f"mycelium_dim {db.dim}",
            "# HELP mycelium_readonly Whether the database is read-only.",
            "# TYPE mycelium_readonly gauge",
            f"mycelium_readonly {1 if db.readonly else 0}",
            "# HELP mycelium_snapshot_bytes Snapshot file size.",
            "# TYPE mycelium_snapshot_bytes gauge",
            f"mycelium_snapshot_bytes {snapshot.stat().st_size if snapshot.exists() else 0}",
            "# HELP mycelium_wal_bytes Pending WAL size.",
            "# TYPE mycelium_wal_bytes gauge",
            f"mycelium_wal_bytes {wal_bytes}",
            "# HELP mycelium_fit_generation Codec fit generation.",
            "# TYPE mycelium_fit_generation gauge",
            f"mycelium_fit_generation {stats.get('fit_generation') or 0}",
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

    def _transaction(self):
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
            if name == "put":
                if not isinstance(operation.get("vector"), list):
                    raise ValueError(f"operation {position} needs a vector array")
                prepared.append(
                    {
                        "op": "put",
                        "key": key,
                        "vector": operation["vector"],
                        "payload": operation.get("payload"),
                    }
                )
            elif name == "delete":
                prepared.append({"op": "delete", "key": key})
            else:
                raise ValueError(f"operation {position} has unknown op: {name!r}")
        with self.server.api.write_lock():
            result = self.server.api.db.write_batch(prepared)
        self._send(
            200,
            {
                "written": result.written,
                "deleted": result.deleted,
                "count": result.count,
            },
        )

    def _delete(self, table, key):
        self._writable()
        with self.server.api.write_lock():
            self.server.api.db.delete(key)
        self._send(200, {"key": key, "deleted": True})

    def _writable(self):
        if getattr(self, "scope", "admin") not in ("write", "admin"):
            raise PermissionError("write scope required")
        if self.server.api.db.readonly:
            raise PermissionError("database is read-only")

    def _body(self, *, allow_list: bool = False):
        if (self.headers.get("Transfer-Encoding") or "").lower() not in (
            "",
            "identity",
        ):
            self.close_connection = True
            raise ValueError("chunked request bodies are not supported")
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError as error:
            self.close_connection = True
            raise ValueError("Content-Length must be an integer") from error
        if length < 0:
            self.close_connection = True
            raise ValueError("Content-Length must be non-negative")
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
        self.end_headers()
        self.server.api.metrics.response(status)
        self.wfile.write(data)

    def _send(self, status: int, payload, headers: dict | None = None):
        body = b"" if payload is None else json.dumps(
            _jsonable(payload), sort_keys=True, separators=(",", ":"), allow_nan=False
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
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.server.api.metrics.response(status)
        if body:
            self.wfile.write(body)


def _database_bytes(db) -> int:
    total = 0
    for path in (getattr(db, "path", None), getattr(db.store, "log_path", None)):
        if not path:
            continue
        try:
            candidate = Path(path)
            if candidate.is_file():
                total += candidate.stat().st_size
        except OSError:
            continue
    return total


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return _jsonable(value.tolist())
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return list(bytes(value))
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _reject_constant(value):
    raise ValueError(f"invalid JSON constant: {value}")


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
