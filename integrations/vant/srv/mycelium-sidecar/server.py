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

import json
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

VERSION = "mycelium-sidecar/0.1.0"
CONTRACT = 1


def make_server(backend, host: str = "127.0.0.1", port: int = 8765, token=None):
    class MyceliumHandler(BaseHTTPRequestHandler):
        server_version = "MyceliumSidecar/0.1.0"
        protocol_version = "HTTP/1.1"

        def _send_json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_error(
            self,
            status: int,
            code: str,
            message: str,
            request_id: str | None = None,
        ) -> None:
            payload = {"ok": False, "code": code, "error": message}
            if request_id is not None:
                payload["request_id"] = request_id
            self._send_json(status, payload)

        def _read_body(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                body = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON: {exc}") from None
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
            return body

        def _authorized(self) -> bool:
            if not token:
                return True
            provided = self.headers.get("X-Mycelium-Token")
            if not provided:
                auth = self.headers.get("Authorization", "")
                if auth.startswith("Bearer "):
                    provided = auth[7:]
            return provided == token

        def do_GET(self) -> None:
            if self.path == "/health":
                healthy = backend.healthy()
                payload = {
                    "ok": healthy,
                    "service": "mycelium",
                    "contract": CONTRACT,
                    "version": VERSION,
                    **backend.stats(),
                }
                error = backend.health_error()
                if error is not None:
                    payload["code"] = "database_locked"
                    payload["error"] = error
                return self._send_json(200 if healthy else 503, payload)
            self._send_error(404, "not_found", f"not found: {self.path}")

        def do_POST(self) -> None:
            try:
                body = self._read_body()
            except ValueError as exc:
                return self._send_error(400, "invalid_json", str(exc))
            if not self._authorized():
                return self._send_error(405, "bad_token", "bad token")

            path = self.path
            try:
                if path == "/index":
                    items = body.get("items")
                    if items is None and "vector" in body:
                        items = [body]
                    result = backend.index(items)
                    return self._send_json(200, {"ok": True, **result})
                if path == "/search":
                    top_k = normalize_top_k(
                        body.get("top_k", body.get("topK", 5))
                    )
                    results = backend.search(body.get("vector"), top_k)
                    return self._send_json(
                        200, {"ok": True, "top_k": top_k, "results": results}
                    )
                if path == "/delete":
                    deleted = backend.delete(body.get("id", ""))
                    return self._send_json(
                        200, {"ok": True, "deleted": deleted}
                    )
                if path == "/flush":
                    return self._send_json(200, {"ok": True, **backend.flush()})
                if path == "/reset":
                    return self._send_json(200, {"ok": True, **backend.reset()})
                if path == "/stop":
                    self._send_json(200, {"ok": True})
                    threading.Thread(
                        target=self.server.shutdown, daemon=True
                    ).start()
                    return
                self._send_error(404, "not_found", f"not found: {path}")
            except SidecarRequestError as exc:
                self._send_error(400, exc.code, str(exc))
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
