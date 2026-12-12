"""Minimal JSON HTTP API over the SQL engine and one Mycelium collection.

This is the stage-2 HTTP surface described in the SQL decision record. It
reuses ``Engine``, ``Catalog``, ``SearchBudget``, and the same result objects as
the PostgreSQL wire server, so the two surfaces cannot drift into separate
query implementations.

The server is intentionally small: standard-library HTTP, one collection, JSON
only, optional bearer token, and no authentication beyond that token. Put it
behind a trusted proxy or bind it to localhost.
"""

from __future__ import annotations

import hmac
import json
import math
import multiprocessing
import os
import signal
import socket
import threading
import time
import traceback
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

from . import __version__
from .db import MyceliumDB
from .sql.catalog import Catalog
from .sql.executor import Engine, SQLError

MAX_BODY = 1_048_576
MAX_LIMIT = 1000


class _ThreadingHTTPServer(ThreadingHTTPServer):
    request_queue_size = 128


class _ReusableThreadingHTTPServer(_ThreadingHTTPServer):
    allow_reuse_port = True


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
        reuse_port: bool = False,
    ):
        self.db = db
        self.engine = engine or Engine(db, Catalog.from_store(db))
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
            or request_timeout <= 0
        ):
            raise ValueError("request_timeout must be a positive number or None")
        if not isinstance(reuse_port, bool):
            raise ValueError("reuse_port must be a boolean")
        if reuse_port and not hasattr(socket, "SO_REUSEPORT"):
            raise ValueError("reuse_port requires SO_REUSEPORT")
        self.max_body = max_body
        self.max_concurrent = max_concurrent
        self.request_timeout = (
            float(request_timeout) if request_timeout is not None else None
        )
        self.reuse_port = reuse_port
        self.concurrent_reads = db.readonly
        self._metrics_lock = threading.Lock()
        self._requests_total = 0
        self._active_requests = 0
        self._peak_active_requests = 0
        self._active_connections = 0
        self._peak_active_connections = 0
        self._rejected_total = 0
        self._timeouts_total = 0
        self._responses = {}
        self.semaphore = (
            threading.BoundedSemaphore(max_concurrent)
            if max_concurrent is not None
            else None
        )
        self.lock = threading.Lock()
        server_class = (
            _ReusableThreadingHTTPServer if reuse_port else _ThreadingHTTPServer
        )
        self.server = server_class((host, port), _Handler)
        self.server.api = self
        self.server.daemon_threads = True
        self.thread = None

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

    def note_connection_start(self):
        with self._metrics_lock:
            self._active_connections += 1
            self._peak_active_connections = max(
                self._peak_active_connections, self._active_connections
            )

    def note_connection_end(self):
        with self._metrics_lock:
            self._active_connections = max(0, self._active_connections - 1)

    def note_request_start(self):
        with self._metrics_lock:
            self._requests_total += 1
            self._active_requests += 1
            self._peak_active_requests = max(
                self._peak_active_requests, self._active_requests
            )

    def note_request_end(self):
        with self._metrics_lock:
            self._active_requests = max(0, self._active_requests - 1)

    def note_rejected(self):
        with self._metrics_lock:
            self._rejected_total += 1

    def note_timeout(self):
        with self._metrics_lock:
            self._timeouts_total += 1

    def note_response(self, status: int):
        with self._metrics_lock:
            key = str(status)
            self._responses[key] = self._responses.get(key, 0) + 1

    def metrics_snapshot(self) -> dict:
        with self._metrics_lock:
            return {
                "requests_total": self._requests_total,
                "responses": dict(sorted(self._responses.items())),
                "active_requests": self._active_requests,
                "peak_active_requests": self._peak_active_requests,
                "active_connections": self._active_connections,
                "peak_active_connections": self._peak_active_connections,
                "rejected_total": self._rejected_total,
                "timeouts_total": self._timeouts_total,
                "admission_limit": self.max_concurrent,
                "request_timeout_s": self.request_timeout,
            }

    @property
    def host(self) -> str:
        return self.server.server_address[0]

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def start(self) -> "HttpApiServer":
        if self.thread is None:
            self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
            self.thread.start()
        return self

    def serve_forever(self) -> None:
        self.server.serve_forever()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None

    def __enter__(self) -> "HttpApiServer":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()


def _serve_http_worker(
    db,
    host,
    port,
    token,
    api_keys,
    cors,
    max_body,
    max_concurrent,
    request_timeout,
    table,
    key,
    vector,
    ready,
    rayon_threads,
):
    def stop_worker(signum, frame):
        raise SystemExit(0)

    for signum in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(signum, stop_worker)
        except (ValueError, OSError):
            pass
    try:
        os.environ["RAYON_NUM_THREADS"] = str(rayon_threads)
        engine = Engine(
            db,
            Catalog.from_store(db, table=table, key=key, vector=vector),
        )
        server = HttpApiServer(
            db,
            engine=engine,
            host=host,
            port=port,
            token=token,
            api_keys=api_keys,
            cors=cors,
            max_body=max_body,
            max_concurrent=max_concurrent,
            request_timeout=request_timeout,
            reuse_port=True,
        )
        server.start()
        ready.set()
        try:
            server.thread.join()
        finally:
            server.stop()
    except SystemExit:
        raise
    except BaseException:
        traceback.print_exc()
        raise


def serve_http_workers(
    db: MyceliumDB,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    workers: int = 2,
    token: str | None = None,
    api_keys: dict[str, str] | None = None,
    cors: str = "*",
    max_body: int = MAX_BODY,
    max_concurrent: int | None = None,
    request_timeout: float | None = None,
    table: str = "documents",
    key: str = "id",
    vector: str = "embedding",
    on_ready=None,
) -> tuple[str, int]:
    """Serve a read-only database from several forked HTTP workers.

    The parent opens and warms the database, then forks. Workers share the
    read-only arrays through copy-on-write and bind the same port with
    ``SO_REUSEPORT``. Writes and non-POSIX hosts are rejected.
    """
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 2:
        raise ValueError("workers must be an integer >= 2")
    if os.name != "posix":
        raise ValueError("--workers >1 requires POSIX")
    if not hasattr(socket, "SO_REUSEPORT"):
        raise ValueError("--workers >1 requires SO_REUSEPORT")
    if not db.readonly:
        raise ValueError("--workers >1 requires a read-only database")

    reservation = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    reservation.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    reservation.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    try:
        reservation.bind((host, port))
        actual_port = reservation.getsockname()[1]
    except Exception:
        reservation.close()
        raise

    context = multiprocessing.get_context("fork")
    ready = [context.Event() for _ in range(workers)]
    processes = []
    rayon_threads = max(1, (os.cpu_count() or 1) // workers)
    os.environ["RAYON_NUM_THREADS"] = str(rayon_threads)

    stop = threading.Event()

    def handle_signal(signum, frame):
        stop.set()

    previous = {}
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            previous[signum] = signal.signal(signum, handle_signal)
        except (ValueError, OSError):
            pass
    try:
        for index in range(workers):
            process = context.Process(
                target=_serve_http_worker,
                args=(
                    db,
                    host,
                    actual_port,
                    token,
                    api_keys,
                    cors,
                    max_body,
                    max_concurrent,
                    request_timeout,
                    table,
                    key,
                    vector,
                    ready[index],
                    rayon_threads,
                ),
                name=f"mycelium-http-{index}",
            )
            process.start()
            processes.append(process)

        deadline = time.monotonic() + 30.0
        for index, process in enumerate(processes):
            while not ready[index].is_set():
                if stop.is_set():
                    raise RuntimeError("stopped before workers were ready")
                if not process.is_alive():
                    raise RuntimeError(f"HTTP worker {index} exited before ready")
                if time.monotonic() > deadline:
                    raise RuntimeError(
                        f"HTTP worker {index} did not become ready"
                    )
                time.sleep(0.05)
        reservation.close()
        reservation = None

        if on_ready is not None:
            on_ready(host, actual_port)

        while not stop.is_set():
            for index, process in enumerate(processes):
                if not process.is_alive():
                    raise RuntimeError(f"HTTP worker {index} exited")
            stop.wait(0.5)
    finally:
        if reservation is not None:
            reservation.close()
        for process in processes:
            if process.is_alive():
                process.terminate()
        for process in processes:
            process.join(timeout=5)
        for process in processes:
            if process.is_alive():
                process.kill()
                process.join(timeout=5)
        for signum, handler in previous.items():
            try:
                signal.signal(signum, handler)
            except (ValueError, OSError):
                pass
    return host, actual_port


class _Handler(BaseHTTPRequestHandler):
    server_version = "MyceliumHTTP/1"
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        self.server.api.note_connection_start()
        if self.server.api.request_timeout is not None:
            self.connection.settimeout(self.server.api.request_timeout)

    def finish(self):
        try:
            super().finish()
        finally:
            self.server.api.note_connection_end()

    def handle_one_request(self):
        self.requestline = ""
        super().handle_one_request()
        if self.close_connection and not self.requestline:
            self.server.api.note_timeout()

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
        api.note_request_start()
        try:
            if not self._authorized():
                return self._error(401, "unauthorized", "401")
            if api.semaphore is None:
                return self._dispatch_inner(method)
            if not api.semaphore.acquire(blocking=False):
                api.note_rejected()
                return self._error(
                    503, "server busy", "53300", retry_after="1"
                )
            try:
                return self._dispatch_inner(method)
            finally:
                api.semaphore.release()
        finally:
            api.note_request_end()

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
            if len(parts) >= 3 and parts[:2] == ["v1", "collections"]:
                return self._collection(method, parts[2], parts[3:], query)
            return self._error(404, "not found", "404")
        except SQLError as error:
            self._error(400, str(error), error.code)
        except PermissionError as error:
            self._error(403, str(error), "42501")
        except TimeoutError:
            self.server.api.note_timeout()
            self.close_connection = True
            try:
                self._error(408, "request timeout", "57014")
            except OSError:
                pass
        except (ValueError, TypeError, KeyError) as error:
            self._error(400, str(error), "22023")
        except Exception as error:
            self._error(500, f"{type(error).__name__}: {error}", "XX000")

    def _authorized(self) -> bool:
        api = self.server.api
        if not api.token and not api.api_keys:
            self.scope = "admin"
            return True
        supplied = self.headers.get("Authorization", "")
        if api.token and hmac.compare_digest(supplied, f"Bearer {api.token}"):
            self.scope = "admin"
            return True
        for token, scope in api.api_keys.items():
            if hmac.compare_digest(supplied, f"Bearer {token}"):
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
                "request_timeout_s": api.request_timeout,
                "service": api.metrics_snapshot(),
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
        if max_rows is not None and (
            not isinstance(max_rows, int)
            or isinstance(max_rows, bool)
            or max_rows < 0
            or max_rows > MAX_LIMIT
        ):
            raise ValueError(
                f"max_rows must be an integer between 0 and {MAX_LIMIT}"
            )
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

    def _collection(self, method: str, name: str, rest: list[str], query: dict):
        api = self.server.api
        try:
            table = api.engine.catalog.table(name)
        except KeyError:
            return self._error(404, f"collection not found: {name}", "42P01")
        if rest == ["search"] and method == "POST":
            return self._search(table)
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
        if not isinstance(k, int) or k <= 0 or k > MAX_LIMIT:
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
                vector, k=k, where=where, budget=budget, source=source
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
        db = self.server.api.db
        stats = db.stats()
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
        ]
        service = self.server.api.metrics_snapshot()
        lines.extend(
            [
                "# HELP mycelium_http_requests_total HTTP requests received.",
                "# TYPE mycelium_http_requests_total counter",
                f"mycelium_http_requests_total {service['requests_total']}",
                "# HELP mycelium_http_active_requests Requests in flight.",
                "# TYPE mycelium_http_active_requests gauge",
                f"mycelium_http_active_requests {service['active_requests']}",
                "# HELP mycelium_http_peak_active_requests Peak in-flight requests.",
                "# TYPE mycelium_http_peak_active_requests gauge",
                f"mycelium_http_peak_active_requests {service['peak_active_requests']}",
                "# HELP mycelium_http_active_connections Open HTTP connections.",
                "# TYPE mycelium_http_active_connections gauge",
                f"mycelium_http_active_connections {service['active_connections']}",
                "# HELP mycelium_http_peak_active_connections Peak open connections.",
                "# TYPE mycelium_http_peak_active_connections gauge",
                f"mycelium_http_peak_active_connections {service['peak_active_connections']}",
                "# HELP mycelium_http_rejected_total Requests rejected by admission control.",
                "# TYPE mycelium_http_rejected_total counter",
                f"mycelium_http_rejected_total {service['rejected_total']}",
                "# HELP mycelium_http_timeouts_total Socket timeouts and idle closes.",
                "# TYPE mycelium_http_timeouts_total counter",
                f"mycelium_http_timeouts_total {service['timeouts_total']}",
            ]
        )
        for status, count in service["responses"].items():
            lines.append(
                f'mycelium_http_responses_total{{status="{status}"}} {count}'
            )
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

    def _body(self):
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError as error:
            raise ValueError("Content-Length must be an integer") from error
        if length < 0:
            raise ValueError("Content-Length must be non-negative")
        if length > self.server.api.max_body:
            raise ValueError("request body is too large")
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("truncated request body")
        try:
            data = json.loads(raw, parse_constant=_reject_constant)
        except json.JSONDecodeError as error:
            raise ValueError(f"invalid JSON: {error.msg}") from error
        if not isinstance(data, dict):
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

    def _send_text(self, status: int, text: str):
        self.server.api.note_response(status)
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", self.server.api.cors)
        self.end_headers()
        self.wfile.write(data)

    def _send(self, status: int, payload, headers: dict | None = None):
        self.server.api.note_response(status)
        body = b"" if payload is None else json.dumps(
            _jsonable(payload), sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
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
        if body:
            self.wfile.write(body)


def _jsonable(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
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
