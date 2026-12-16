"""Read-only HTTP server for ``MYCS4`` snapshots with scoped bearer tokens.

The JSON API in :mod:`mycelium_ext.connectors.http_api_server` serves a live
collection. A portable snapshot is a different artifact: it is immutable,
range-readable, and often lives behind a CDN or object store. This server
exposes named ``MYCS4`` files with ``HEAD``, ``Range``, and ``ETag``/
``If-Match`` semantics, and gates every read behind a bearer token whose scope
is ``read``, ``write``, or ``admin``.

Tokens are optional. When no bearer token or API keys are configured, the
server is open and acts as ``admin``, matching the JSON API. A
``snapshot_acl`` restricts non-admin tokens to a named subset of snapshots; a
token that is not listed is refused.
"""

from __future__ import annotations

import hmac
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import __version__

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_CHUNK = 65536
_SCOPES = {"read", "write", "admin"}


class SnapshotServer:
    def __init__(
        self,
        snapshots,
        *,
        host: str = "127.0.0.1",
        port: int = 0,
        token: str | None = None,
        api_keys: dict[str, str] | None = None,
        snapshot_acl: dict[str, set[str] | list[str]] | None = None,
        cors: str = "*",
    ):
        self.snapshots = _normalize_snapshots(snapshots)
        self.token = token
        self.api_keys = dict(api_keys or {})
        for scope in self.api_keys.values():
            if scope not in _SCOPES:
                raise ValueError(f"unknown API key scope: {scope!r}")
        self.snapshot_acl = _normalize_acl(snapshot_acl, self.snapshots)
        self.cors = cors
        self.server = ThreadingHTTPServer((host, port), _Handler)
        self.server.api = self
        self.server.daemon_threads = True
        self.thread = None
        self._serving = False

    @property
    def host(self) -> str:
        return self.server.server_address[0]

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def start(self) -> "SnapshotServer":
        if self.thread is None:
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
        if self._serving or (self.thread is not None and self.thread.is_alive()):
            self.server.shutdown()
        self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=5)
            self.thread = None

    def __enter__(self) -> "SnapshotServer":
        return self.start()

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.stop()


def _normalize_snapshots(snapshots) -> dict[str, Path]:
    if not snapshots:
        raise ValueError("at least one snapshot is required")
    normalized: dict[str, Path] = {}
    for name, value in dict(snapshots).items():
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError(f"invalid snapshot name: {name!r}")
        path = Path(value)
        if not path.is_file():
            raise ValueError(f"snapshot file does not exist: {path}")
        normalized[name] = path.resolve()
    return normalized


def _normalize_acl(snapshot_acl, snapshots) -> dict[str, frozenset[str]]:
    acl: dict[str, frozenset[str]] = {}
    for token, names in (snapshot_acl or {}).items():
        if not isinstance(token, str) or not token:
            raise ValueError("snapshot ACL tokens must be non-empty strings")
        if isinstance(names, (str, bytes)):
            raise ValueError("snapshot ACL names must be an iterable, not a string")
        allowed = frozenset(names)
        if any(not isinstance(name, str) for name in allowed):
            raise ValueError("snapshot ACL names must be strings")
        unknown = allowed - set(snapshots)
        if unknown:
            raise ValueError(
                f"snapshot ACL names unknown snapshots: {', '.join(sorted(unknown))}"
            )
        acl[token] = allowed
    return acl


class _Handler(BaseHTTPRequestHandler):
    server_version = "MyceliumSnapshot/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        return

    def do_OPTIONS(self):
        self._send(204, None)

    def do_HEAD(self):
        self._dispatch("HEAD")

    def do_GET(self):
        self._dispatch("GET")

    def _dispatch(self, method: str):
        try:
            if not self._authorized():
                return
            parts = [unquote(part) for part in urlparse(self.path).path.split("/") if part]
            if method == "GET" and parts in ([], ["health"]):
                return self._health()
            if method == "GET" and parts == ["v1", "snapshots"]:
                return self._list()
            if (
                len(parts) == 3
                and parts[:2] == ["v1", "snapshots"]
                and method in ("GET", "HEAD")
            ):
                return self._snapshot(parts[2])
            return self._error(404, "not found", "404")
        except PermissionError as error:
            self._error(403, str(error), "42501")
        except (ValueError, TypeError) as error:
            self._error(400, str(error), "22023")
        except Exception as error:
            self._error(500, f"{type(error).__name__}: {error}", "XX000")

    def _authorized(self) -> bool:
        api = self.server.api
        if not api.token and not api.api_keys:
            self.scope = "admin"
            self.token = None
            return True
        supplied = self.headers.get("Authorization", "").encode(
            "utf-8", "surrogateescape"
        )
        if api.token and hmac.compare_digest(
            supplied, f"Bearer {api.token}".encode("utf-8", "surrogateescape")
        ):
            self.scope = "admin"
            self.token = api.token
            return True
        for token, scope in api.api_keys.items():
            if hmac.compare_digest(
                supplied, f"Bearer {token}".encode("utf-8", "surrogateescape")
            ):
                self.scope = scope
                self.token = token
                return True
        self._error(401, "unauthorized", "401")
        return False

    def _health(self):
        self._send(
            200,
            {
                "ok": True,
                "name": "mycelium-snapshots",
                "version": __version__,
                "snapshots": self._visible_names(),
                "scope": getattr(self, "scope", "admin"),
            },
        )

    def _list(self):
        self._readable()
        entries = []
        for name in self._visible_names():
            stat = self.server.api.snapshots[name].stat()
            entries.append({"name": name, "size": stat.st_size, "etag": _etag(stat)})
        self._send(200, {"snapshots": entries, "count": len(entries)})

    def _snapshot(self, name: str):
        api = self.server.api
        path = api.snapshots.get(name)
        if path is None:
            return self._error(404, f"snapshot not found: {name}", "42P01")
        self._readable()
        if not self._allowed(name):
            return self._error(403, f"snapshot forbidden: {name}", "42501")
        stat = path.stat()
        etag = _etag(stat)
        if_match = (self.headers.get("If-Match") or "").strip()
        if if_match and if_match != "*" and if_match != etag:
            return self._error(412, "ETag mismatch", "412")
        range_header = self.headers.get("Range")
        if range_header:
            try:
                start, end = _parse_range(range_header, stat.st_size)
            except ValueError:
                return self._range_not_satisfiable(stat.st_size, etag)
            return self._send_file(path, stat, etag, 206, start, end - start + 1)
        return self._send_file(path, stat, etag, 200, 0, stat.st_size)

    def _readable(self):
        if getattr(self, "scope", "admin") not in _SCOPES:
            raise PermissionError("read scope required")

    def _visible_names(self) -> list[str]:
        return [
            name
            for name in sorted(self.server.api.snapshots)
            if self._allowed(name)
        ]

    def _allowed(self, name: str) -> bool:
        acl = self.server.api.snapshot_acl
        if not acl:
            return True
        if getattr(self, "scope", "admin") == "admin":
            return True
        allowed = acl.get(getattr(self, "token", None))
        return bool(allowed and name in allowed)

    def _send_file(self, path: Path, stat, etag: str, status: int, start: int, length: int):
        with open(path, "rb") as handle:
            self.send_response(status)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("ETag", etag)
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header(
                    "Content-Range", f"bytes {start}-{start + length - 1}/{stat.st_size}"
                )
            self._cors()
            self.end_headers()
            if self.command == "HEAD" or length == 0:
                return
            handle.seek(start)
            remaining = length
            while remaining > 0:
                chunk = handle.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)
            if remaining:
                self.close_connection = True

    def _range_not_satisfiable(self, size: int, etag: str):
        self.send_response(416)
        self.send_header("Content-Range", f"bytes */{size}")
        self.send_header("Content-Length", "0")
        self.send_header("ETag", etag)
        self._cors()
        self.end_headers()

    def _error(self, status: int, message: str, code: str):
        self._send(status, {"error": {"message": message, "code": code}})

    def _cors(self):
        if self.server.api.cors:
            self.send_header("Access-Control-Allow-Origin", self.server.api.cors)
            self.send_header(
                "Access-Control-Allow-Headers", "Authorization, Content-Type, Range, If-Match"
            )
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
            self.send_header(
                "Access-Control-Expose-Headers",
                "Content-Range, ETag, Accept-Ranges, Content-Length",
            )

    def _send(self, status: int, payload):
        body = b"" if payload is None else json.dumps(
            payload, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        self.send_response(status)
        self._cors()
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)


def _etag(stat) -> str:
    return f'"{stat.st_size:x}-{stat.st_mtime_ns:x}"'


def _parse_range(value: str, size: int) -> tuple[int, int]:
    if not value.startswith("bytes="):
        raise ValueError("unsupported Range unit")
    spec = value[6:].strip()
    if not spec or "," in spec:
        raise ValueError("only one byte range is supported")
    first, separator, last = spec.partition("-")
    if not separator:
        raise ValueError("invalid Range header")
    if first == "":
        if not last.isdigit() or int(last) <= 0:
            raise ValueError("invalid suffix range")
        start = max(size - int(last), 0)
        end = size - 1
    else:
        if not first.isdigit() or (last and not last.isdigit()):
            raise ValueError("invalid Range header")
        start = int(first)
        end = int(last) if last else size - 1
    if size <= 0 or start >= size or end < start:
        raise ValueError("range is not satisfiable")
    return start, min(end, size - 1)
