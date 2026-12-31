"""How the client treats relay answers: bounded retries, and refusing bad ones."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mycelium import cli, gistory
from mycelium.gistory import GistoryClient, GistoryError


class FakeRelay:
    """A relay whose answer is a function of the route and how often it was asked."""

    def __init__(self, responder):
        self.responder = responder
        self.requests = []
        self._lock = threading.Lock()
        self._counts = {}
        relay = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _answer(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                route = self.path.split("?", 1)[0]
                with relay._lock:
                    index = relay._counts.get(route, 0)
                    relay._counts[route] = index + 1
                    relay.requests.append((self.command, route, body))
                status, headers, payload = relay.responder(route, index)
                if not isinstance(payload, bytes):
                    payload = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = _answer
            do_POST = _answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self.server.server_address[:2]
        return f"http://{host}:{port}"

    def route_requests(self, route: str) -> int:
        return sum(1 for _, asked, _ in self.requests if asked == route)

    def __enter__(self) -> "FakeRelay":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()


def _client(relay: FakeRelay) -> GistoryClient:
    return GistoryClient(
        relay=relay.url,
        chain_id="chain-1",
        write_secret="secret",
        device_id="dev-a",
        device_name="alpha",
        passphrase="pass",
        timeout=5,
    )


@pytest.fixture
def sleeps(monkeypatch):
    recorded = []
    monkeypatch.setattr(gistory.time, "sleep", recorded.append)
    return recorded


def test_a_429_then_success_retries_once_and_pushes_once(sleeps):
    def responder(route, index):
        if route == "/sync/push":
            if index == 0:
                return 429, {"Retry-After": "1"}, {"error": "slow down"}
            return 200, {}, {"seq": 7}
        return 200, {}, {"serverSeq": 0}

    with FakeRelay(responder) as relay:
        client = _client(relay)
        assert client.push({"schema": "mycelium-colony@1"})["seq"] == 7
        assert relay.route_requests("/sync/push") == 2
        assert sleeps == [1.0]


def test_an_endless_429_gives_up_after_the_attempt_bound(sleeps):
    with FakeRelay(lambda route, index: (429, {"Retry-After": "1"}, {})) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError) as caught:
            client.handshake()
        assert caught.value.status == 429
        assert relay.route_requests("/sync/handshake") == 3
        assert sleeps == [1.0, 1.0]


def test_retry_after_is_clamped_to_one_relay_window(sleeps):
    with FakeRelay(
        lambda route, index: (429, {"Retry-After": "600"}, {})
    ) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError):
            client.handshake()
        assert sleeps == [gistory._RETRY_CEILING_SECONDS] * 2


def test_a_zero_retry_after_waits_the_floor(sleeps):
    def responder(route, index):
        if index == 0:
            return 429, {"Retry-After": "0"}, {}
        return 200, {}, {"serverSeq": 3, "devices": []}

    with FakeRelay(responder) as relay:
        client = _client(relay)
        assert client.handshake()["serverSeq"] == 3
        assert sleeps == [gistory._RETRY_FLOOR_SECONDS]


def test_503_is_retried_and_500_is_not(sleeps):
    def flaky(route, index):
        if index == 0:
            return 503, {}, {"error": "database down"}
        return 200, {}, {"serverSeq": 1}

    with FakeRelay(flaky) as relay:
        client = _client(relay)
        assert client.handshake()["serverSeq"] == 1
        assert relay.route_requests("/sync/handshake") == 2

    with FakeRelay(lambda route, index: (500, {}, {"error": "boom"})) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError) as caught:
            client.handshake()
        assert caught.value.status == 500
        assert relay.route_requests("/sync/handshake") == 1
        assert sleeps == [1.0]


def test_an_html_answer_is_refused_without_retrying(sleeps):
    with FakeRelay(
        lambda route, index: (200, {"Content-Type": "text/html"}, b"<html>blocked</html>")
    ) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError, match="non-JSON"):
            client.handshake()
        assert relay.route_requests("/sync/handshake") == 1
        assert sleeps == []


def test_an_empty_answer_is_not_an_empty_colony(sleeps):
    with FakeRelay(lambda route, index: (200, {}, b"")) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError, match="no 'serverSeq'"):
            client.handshake()
        with pytest.raises(GistoryError, match="no 'seq'"):
            client.push({"schema": "mycelium-colony@1"})
        assert relay.route_requests("/sync/handshake") == 1
        assert sleeps == []


def test_a_pull_page_without_blobs_is_refused(sleeps):
    with FakeRelay(lambda route, index: (200, {}, {})) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError, match="no 'blobs'"):
            client.pull()
        assert relay.route_requests("/sync/pull") == 1


def test_a_healthy_pull_page_is_returned(sleeps):
    def responder(route, index):
        return 200, {}, {"blobs": [], "serverSeq": 4}

    with FakeRelay(responder) as relay:
        client = _client(relay)
        pulled = client.pull()
        assert pulled["records"] == []
        assert pulled["head"] == 4


def test_a_blob_that_does_not_decrypt_is_never_an_empty_colony(sleeps):
    def responder(route, index):
        if route == "/sync/pull":
            return 200, {}, {
                "blobs": [{"seq": 1, "deviceId": "dev-b", "data": "AAAA"}],
                "serverSeq": 1,
            }
        return 200, {}, {"serverSeq": 0}

    with FakeRelay(responder) as relay:
        client = _client(relay)
        with pytest.raises(GistoryError, match="undecryptable blob"):
            cli._pull_colony(client)
