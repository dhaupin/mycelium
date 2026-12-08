"""HTTP server for the Mycelium sidecar.

Mirrors the Synmergia bridge shape: stdlib ``ThreadingHTTPServer``, JSON bodies,
``/health``, and a single token for every mutating route. The Vant connector
speaks this wire through ``lib/connectors/mycelium.js``.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
                return self._send_json(
                    200,
                    {
                        "ok": backend.healthy(),
                        "service": "mycelium",
                        "contract": CONTRACT,
                        "version": VERSION,
                        **backend.stats(),
                    },
                )
            self._send_json(404, {"ok": False, "error": f"not found: {self.path}"})

        def do_POST(self) -> None:
            try:
                body = self._read_body()
            except ValueError as exc:
                return self._send_json(400, {"ok": False, "error": str(exc)})
            if not self._authorized():
                return self._send_json(
                    405, {"ok": False, "error": "bad token"}
                )

            path = self.path
            try:
                if path == "/index":
                    items = body.get("items")
                    if items is None and "vector" in body:
                        items = [body]
                    result = backend.index(items)
                    return self._send_json(200, {"ok": True, **result})
                if path == "/search":
                    results = backend.search(
                        body.get("vector"),
                        int(body.get("top_k", body.get("topK", 5))),
                    )
                    return self._send_json(200, {"ok": True, "results": results})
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
                self._send_json(
                    404, {"ok": False, "error": f"not found: {path}"}
                )
            except (ValueError, KeyError, TypeError) as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:  # noqa: BLE001 — keep the sidecar alive
                self._send_json(500, {"ok": False, "error": str(exc)})

        def log_message(self, fmt, *args) -> None:
            pass

    server = ThreadingHTTPServer((host, port), MyceliumHandler)
    server.daemon_threads = True
    return server
