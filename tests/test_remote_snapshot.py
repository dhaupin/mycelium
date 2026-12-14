import json
import os
import subprocess
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from mycelium.portable4 import build_snapshot
from mycelium.remote import HttpRangeSource, RemoteSnapshot

ROOT = Path(__file__).resolve().parents[1]


def test_http_range_source_rejects_invalid_timeouts():
    for timeout in (0, -1, float("nan"), float("inf"), "nope", None, 10**400):
        with pytest.raises(ValueError, match="timeout"):
            HttpRangeSource("http://example.test/snapshot.mycs4", timeout=timeout)


def test_http_range_source_refuses_cross_origin_redirects():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    RedirectHandler.target = "http://127.0.0.1:1/other.mycs4"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        source = HttpRangeSource(
            f"http://127.0.0.1:{server.server_port}/snapshot.mycs4",
            token="secret",
        )
        with pytest.raises(urllib.error.URLError, match="original origin"):
            source.size()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def make_snapshot(tmp_path):
    manifest = {
        "count": 3,
        "dim": 8,
        "code_nbytes": 9,
        "codec": "packed-residual-e8",
    }
    keys = ["alpha", "beta", "gamma"]
    payloads = [{"i": 0}, {"i": 1}, {"i": 2}]
    codes = [bytes([index]) * 9 for index in range(3)]
    path = tmp_path / "remote.mycs4"
    path.write_bytes(build_snapshot(manifest, keys, payloads, codes))
    return path, keys, payloads, codes


class RedirectHandler(BaseHTTPRequestHandler):
    target = ""

    def do_HEAD(self):
        self.send_response(302)
        self.send_header("Location", self.target)
        self.end_headers()

    do_GET = do_HEAD

    def log_message(self, format, *args):
        return


class RangeHandler(BaseHTTPRequestHandler):
    data = b""
    requests = []
    ignore_range = False
    oversize = False
    etag = '"v1"'

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(self.data)))
        self.send_header("ETag", self.etag)
        self.end_headers()

    def do_GET(self):
        RangeHandler.requests.append(self.headers.get("Range"))
        if self.ignore_range or not self.headers.get("Range"):
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.data)))
            self.send_header("ETag", self.etag)
            self.end_headers()
            self.wfile.write(self.data)
            return
        start, end = self.headers["Range"].removeprefix("bytes=").split("-")
        start, end = int(start), int(end)
        if start >= len(self.data) or end < start:
            self.send_response(416)
            self.end_headers()
            return
        body = self.data[start : end + 1]
        if self.oversize:
            body += b"x"
        self.send_response(206)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(self.data)}")
        self.send_header("ETag", self.etag)
        self.end_headers()
        self.wfile.write(body)


def serve(data):
    handler = type(
        "Handler",
        (RangeHandler,),
        {"data": data, "requests": [], "ignore_range": False, "oversize": False, "etag": '"v1"'},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, handler


def test_remote_snapshot_reads_one_record_with_bounded_requests(tmp_path):
    path, keys, payloads, codes = make_snapshot(tmp_path)
    data = path.read_bytes()
    server, handler = serve(data)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/remote.mycs4"
        snapshot = RemoteSnapshot.open(url)
        assert snapshot.count == 3
        assert snapshot.dim == 8
        assert snapshot.manifest["codec"] == "packed-residual-e8"
        key, payload, code = snapshot.record(1)
        assert key == keys[1]
        assert payload == payloads[1]
        assert code == codes[1]
        stats = snapshot.stats()
        assert stats["bytes_read"] < len(data)
        assert stats["requests"] >= 5
        assert all(
            item["length"] < len(data) for item in stats["ranges"]
        )
        assert all(request and request.startswith("bytes=") for request in handler.requests)
    finally:
        server.shutdown()
        server.server_close()


def test_http_source_fails_closed_when_range_is_ignored(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    data = path.read_bytes()
    server, handler = serve(data)
    handler.ignore_range = True
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/remote.mycs4"
        source = HttpRangeSource(url)
        with pytest.raises(ValueError, match="ignored the Range"):
            source.read(64, 8)
    finally:
        server.shutdown()
        server.server_close()


def test_http_source_rejects_an_oversized_range_body(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    server, handler = serve(path.read_bytes())
    handler.oversize = True
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/remote.mycs4"
        source = HttpRangeSource(url)
        source.size()
        with pytest.raises(ValueError, match="wrong number of bytes"):
            source.read(0, 8)
    finally:
        server.shutdown()
        server.server_close()


def test_remote_snapshot_rejects_etag_changes(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    data = path.read_bytes()
    server, handler = serve(data)
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/remote.mycs4"
        source = HttpRangeSource(url)
        source.size()
        handler.etag = '"v2"'
        with pytest.raises(ValueError, match="ETag changed"):
            source.read(0, 64)
    finally:
        server.shutdown()
        server.server_close()


def test_cli_remote_info_and_record(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    server, _ = serve(path.read_bytes())
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    url = f"http://127.0.0.1:{server.server_address[1]}/remote.mycs4"
    try:
        info = subprocess.run(
            [sys.executable, "-m", "mycelium", "remote-info", url, "--json"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert info.returncode == 0, info.stderr
        payload = json.loads(info.stdout)
        assert payload["count"] == 3
        assert payload["bytes_read"] < path.stat().st_size

        record = subprocess.run(
            [sys.executable, "-m", "mycelium", "remote-record", url, "2", "--json"],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert record.returncode == 0, record.stderr
        payload = json.loads(record.stdout)
        assert payload["key"] == "gamma"
        assert payload["payload"] == {"i": 2}
    finally:
        server.shutdown()
        server.server_close()


def test_http_range_source_rejects_non_http_schemes():
    for url in ("file:///etc/passwd", "ftp://example.invalid/snapshot"):
        with pytest.raises(ValueError, match="http:// or https://"):
            HttpRangeSource(url)
