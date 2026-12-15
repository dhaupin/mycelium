"""HTTP server for the Mycelium sidecar.

Mirrors the Synmergia bridge shape: stdlib ``ThreadingHTTPServer``, JSON bodies,
``/health``, and a single token for every mutating route. The Vant connector
speaks this wire through ``lib/connectors/mycelium.js``.

Client errors share one shape::

    {"ok": false, "code": "<stable_code>", "error": "<message>"}

Unexpected faults answer ``500`` with a ``request_id`` instead of leaking the
exception text. A lost writer lock answers ``503`` with ``code``
``database_locked``.
"""

from __future__ import annotations

import hmac
import json
import os
import sys
import threading
import traceback
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from backends import (
    DatabaseLockedError,
    SidecarRequestError,
    normalize_top_k,
)
from mycelium import __version__
from mycelium_ext.srv import SRV_CONTRACT_VERSION, SrvError, builtin_registry

VERSION = f"mycelium-sidecar/{__version__}"
CONTRACT = 2
DEFAULT_MAX_BODY_BYTES = 1024 * 1024


def _configured_body_limit() -> int:
    raw = os.environ.get("MYCELIUM_SIDECAR_MAX_BODY_BYTES")
    if raw is None:
        return DEFAULT_MAX_BODY_BYTES
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(
            "MYCELIUM_SIDECAR_MAX_BODY_BYTES must be a positive integer"
        ) from None
    if value < 1:
        raise ValueError(
            "MYCELIUM_SIDECAR_MAX_BODY_BYTES must be a positive integer"
        )
    return value


READ_ROUTES = {"/search", "/get", "/get-many", "/scan", "/count", "/verify", "/call"}
WRITE_ROUTES = READ_ROUTES | {
    "/index",
    "/put",
    "/write-batch",
    "/update",
    "/compare-and-set",
    "/delete-prefix",
    "/delete",
    "/delete-many",
    "/delete-where",
    "/delete-range",
}
ADMIN_ROUTES = WRITE_ROUTES | {"/reset", "/stop", "/backup", "/flush"}
ROLE_RANK = {"read": 1, "write": 2, "admin": 3}


def _token_records(token=None, tokens=None) -> list[dict]:
    if tokens is not None:
        raw = json.loads(tokens) if isinstance(tokens, str) else tokens
        if isinstance(raw, dict):
            raw = [raw]
        if not isinstance(raw, list):
            raise ValueError("tokens must be a list of token records")
        records = []
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError("each token record must be an object")
            value = item.get("token")
            role = item.get("role", "read")
            if not isinstance(value, str) or not value:
                raise ValueError("each token record needs a token")
            if role not in ROLE_RANK:
                raise ValueError("token role must be read, write, or admin")
            records.append({"token": value, "role": role})
        return records
    if token:
        return [{"token": str(token), "role": "admin"}]
    return []


def _role_allows(role: str, path: str) -> bool:
    allowed = {"read": READ_ROUTES, "write": WRITE_ROUTES, "admin": ADMIN_ROUTES}
    return path in allowed[role]


def make_server(
    backend,
    host: str = "127.0.0.1",
    port: int = 8765,
    token=None,
    max_body_bytes: int | None = None,
    tokens=None,
):
    body_limit = (
        _configured_body_limit() if max_body_bytes is None else int(max_body_bytes)
    )
    if body_limit < 1:
        raise ValueError("max_body_bytes must be positive")
    records = _token_records(token, tokens)
    efi = builtin_registry(backend)
    denied_seen: set[tuple[str, str]] = set()

    class MyceliumHandler(BaseHTTPRequestHandler):
        server_version = f"MyceliumSidecar/{__version__}"
        protocol_version = "HTTP/1.1"

        def _send_json(
            self,
            status: int,
            payload: dict,
            headers: dict[str, str] | None = None,
        ) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _send_error(
            self,
            status: int,
            code: str,
            message: str,
            request_id: str | None = None,
            headers: dict[str, str] | None = None,
        ) -> None:
            payload = {"ok": False, "code": code, "error": message}
            if request_id is not None:
                payload["request_id"] = request_id
            self._send_json(status, payload, headers=headers)

        def _content_length(self) -> int:
            raw = self.headers.get("Content-Length")
            if raw is None:
                raise SidecarRequestError(
                    "length_required", "Content-Length is required"
                )
            try:
                length = int(raw)
            except ValueError:
                raise SidecarRequestError(
                    "length_invalid", "Content-Length must be an integer"
                ) from None
            if length < 0:
                raise SidecarRequestError(
                    "length_invalid", "Content-Length must not be negative"
                )
            if length > body_limit:
                raise SidecarRequestError(
                    "body_too_large",
                    f"body exceeds {body_limit} bytes",
                )
            return length

        def _read_body(self, length: int) -> dict:
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise SidecarRequestError(
                    "body_incomplete", "request body ended early"
                )
            try:
                body = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON: {exc}") from None
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            return body

        def _caller(self) -> dict | None:
            if not records:
                return {"auth": "none", "role": "admin"}
            provided = self.headers.get("X-Mycelium-Token")
            if not provided:
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer "):
                    provided = auth[7:]
            matched = None
            for record in records:
                if hmac.compare_digest(provided or "", record["token"]):
                    matched = record
            if matched is None:
                return None
            return {"auth": "token", "role": matched["role"]}

        def _forbidden(self, role: str, path: str) -> None:
            key = (role, path)
            if key not in denied_seen:
                denied_seen.add(key)
                print(
                    f"mycelium sidecar: {role} token forbidden on {path}",
                    file=sys.stderr,
                    flush=True,
                )
            self.close_connection = True
            self._send_error(
                403,
                "MYCELIUM_FORBIDDEN",
                "token role cannot use this route",
                headers={"Connection": "close"},
            )

        def do_GET(self) -> None:
            if self.path == "/health":
                healthy = backend.healthy()
                caller = self._caller() or {"auth": "token", "role": None}
                payload = {
                    "ok": healthy,
                    "service": "mycelium",
                    "contract": CONTRACT,
                    "srv_contract": SRV_CONTRACT_VERSION,
                    "version": VERSION,
                    **backend.stats(),
                    "auth": caller["auth"],
                    "role": caller["role"],
                    "functions": efi.manifest(),
                }
                error = backend.health_error()
                if error is not None:
                    payload["code"] = backend.health_code()
                    payload["error"] = error
                return self._send_json(200 if healthy else 503, payload)
            self._send_error(404, "not_found", f"not found: {self.path}")

        def do_POST(self) -> None:
            caller = self._caller()
            if caller is None:
                self.close_connection = True
                return self._send_error(
                    401,
                    "unauthorized",
                    "missing or invalid token",
                    headers={
                        "WWW-Authenticate": "Bearer",
                        "Connection": "close",
                    },
                )
            if not _role_allows(caller["role"], self.path):
                return self._forbidden(caller["role"], self.path)
            try:
                length = self._content_length()
                body = self._read_body(length)
            except SidecarRequestError as exc:
                status = {
                    "body_too_large": 413,
                    "length_required": 411,
                }.get(exc.code, 400)
                headers = {"Connection": "close"} if status == 413 else None
                if status == 413:
                    self.close_connection = True
                return self._send_error(status, exc.code, str(exc), headers=headers)
            except ValueError as exc:
                return self._send_error(400, "invalid_json", str(exc))

            path = self.path
            collection = body.get("collection", "default")
            try:
                if path == "/call":
                    name = body.get("function")
                    result = efi.call(name, body.get("args"))
                    return self._send_json(
                        200, {"ok": True, "function": name, "result": result}
                    )
                if path == "/index":
                    items = body.get("items")
                    if items is None and "vector" in body:
                        items = [body]
                    result = backend.index(items, collection=collection)
                    return self._send_json(200, {"ok": True, **result})
                if path == "/search":
                    top_k = normalize_top_k(
                        body.get("top_k", body.get("topK", 5))
                    )
                    result = backend.search(
                        body.get("vector"),
                        top_k,
                        where=body.get("where"),
                        prefix=body.get("prefix"),
                        after=body.get("after"),
                        before=body.get("before"),
                        explain=body.get("explain", False),
                        collection=collection,
                    )
                    payload = {"ok": True, "top_k": top_k}
                    if isinstance(result, dict):
                        payload.update(result)
                    else:
                        payload["results"] = result
                        payload.update(backend.last_search)
                    return self._send_json(200, payload)
                if path == "/verify":
                    return self._send_json(
                        200, backend.verify(collection=body.get("collection"))
                    )
                if path == "/backup":
                    result = backend.backup(
                        body.get("path"), collection=body.get("collection")
                    )
                    return self._send_json(200, {"ok": True, **result})
                if path == "/get":
                    item = backend.get(
                        body.get("id"), collection=collection
                    )
                    return self._send_json(200, {"ok": True, **item})
                if path == "/get-many":
                    items = backend.get_many(
                        body.get("ids"), collection=collection
                    )
                    return self._send_json(
                        200, {"ok": True, "items": items}
                    )
                if path == "/scan":
                    page = backend.scan(
                        prefix=body.get("prefix"),
                        after=body.get("after"),
                        before=body.get("before"),
                        limit=body.get("limit", 100),
                        reverse=body.get("reverse", False),
                        where=body.get("where"),
                        include_vectors=body.get("include_vectors", False),
                        collection=collection,
                    )
                    return self._send_json(200, {"ok": True, **page})
                if path == "/count":
                    total = backend.count(
                        where=body.get("where"),
                        prefix=body.get("prefix"),
                        after=body.get("after"),
                        before=body.get("before"),
                        collection=collection,
                    )
                    return self._send_json(200, {"ok": True, "count": total})
                if path == "/put":
                    result = backend.put(body, collection=collection)
                    return self._send_json(200, {"ok": True, **result})
                if path == "/write-batch":
                    result = backend.write_batch(
                        body.get("ops"), collection=collection
                    )
                    return self._send_json(200, {"ok": True, **result})
                if path == "/compare-and-set":
                    result = backend.compare_and_set(
                        body, collection=collection
                    )
                    return self._send_json(200, {"ok": True, **result})
                if path == "/update":
                    return self._send_json(
                        200, backend.update(body, collection=collection)
                    )
                if path == "/delete-prefix":
                    deleted = backend.delete_prefix(
                        body.get("prefix"), collection=collection
                    )
                    return self._send_json(
                        200, {"ok": True, "deleted": deleted}
                    )
                if path == "/delete-many":
                    result = backend.delete_many(
                        body.get("ids"), collection=collection
                    )
                    return self._send_json(200, {"ok": True, **result})
                if path == "/delete-where":
                    deleted = backend.delete_where(
                        where=body.get("where"),
                        prefix=body.get("prefix"),
                        after=body.get("after"),
                        before=body.get("before"),
                        collection=collection,
                    )
                    return self._send_json(
                        200, {"ok": True, "deleted": deleted}
                    )
                if path == "/delete-range":
                    deleted = backend.delete_range(
                        start=body.get("start"),
                        end=body.get("end"),
                        collection=collection,
                    )
                    return self._send_json(
                        200, {"ok": True, "deleted": deleted}
                    )
                if path == "/delete":
                    deleted = backend.delete(
                        body.get("id", ""), collection=collection
                    )
                    return self._send_json(
                        200, {"ok": True, "deleted": deleted}
                    )
                if path == "/flush":
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            **backend.flush(collection=body.get("collection")),
                        },
                    )
                if path == "/reset":
                    return self._send_json(
                        200,
                        {
                            "ok": True,
                            **backend.reset(collection=body.get("collection")),
                        },
                    )
                if path == "/stop":
                    self._send_json(200, {"ok": True})
                    threading.Thread(
                        target=self.server.shutdown, daemon=True
                    ).start()
                    return
                self._send_error(404, "not_found", f"not found: {path}")
            except SrvError as exc:
                self._send_error(exc.status, exc.code, exc.message)
            except SidecarRequestError as exc:
                self._send_error(exc.status, exc.code, str(exc))
            except (ValueError, KeyError, TypeError) as exc:
                self._send_error(400, "bad_request", str(exc))
            except DatabaseLockedError as exc:
                self._send_error(503, "database_locked", str(exc))
            except Exception:  # noqa: BLE001 — keep the sidecar alive
                request_id = uuid.uuid4().hex[:12]
                print(
                    f"mycelium sidecar internal error {request_id}",
                    file=sys.stderr,
                    flush=True,
                )
                traceback.print_exc()
                self._send_error(
                    500,
                    "internal_error",
                    "internal server error",
                    request_id=request_id,
                )

        def log_message(self, fmt, *args) -> None:
            pass

    server = ThreadingHTTPServer((host, port), MyceliumHandler)
    server.daemon_threads = True
    return server
