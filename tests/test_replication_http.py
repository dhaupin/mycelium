"""T115: remote replication through the JSON HTTP API."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import mycelium.replication as replication
from mycelium import (
    HttpReplicationTarget,
    MyceliumDB,
    ReplicationConflict,
    ReplicationError,
    replicate,
)
from mycelium_ext.connectors.http_api import HttpApiServer


class RedirectHandler(BaseHTTPRequestHandler):
    target = ""

    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", self.target)
        self.end_headers()

    def log_message(self, format, *args):
        return


def test_http_replication_target_refuses_cross_origin_redirects():
    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    RedirectHandler.target = "http://127.0.0.1:1/health"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        target = HttpReplicationTarget(
            f"http://127.0.0.1:{server.server_port}", token="secret"
        )
        with pytest.raises(ReplicationError, match="original origin"):
            target.health()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class OversizedHandler(BaseHTTPRequestHandler):
    status = 200

    def do_GET(self):
        body = b"x" * 33
        self.send_response(self.status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def test_http_replication_target_caps_response_size(monkeypatch):
    monkeypatch.setattr(replication, "MAX_RESPONSE_BYTES", 32)
    server = ThreadingHTTPServer(("127.0.0.1", 0), OversizedHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        target = HttpReplicationTarget(
            f"http://127.0.0.1:{server.server_port}"
        )
        with pytest.raises(ReplicationError, match="exceeds 32 bytes"):
            target.health()
        OversizedHandler.status = 500
        with pytest.raises(ReplicationError, match="exceeds 32 bytes"):
            target.health()
    finally:
        OversizedHandler.status = 200
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_replication_target_rejects_bad_connection_settings():
    with pytest.raises(ValueError, match="base_url"):
        HttpReplicationTarget(None)
    with pytest.raises(ValueError, match="timeout"):
        HttpReplicationTarget("http://example.test", timeout=0)
    with pytest.raises(ValueError, match="timeout"):
        HttpReplicationTarget("http://example.test", timeout=float("nan"))
    with pytest.raises(ValueError, match="timeout"):
        HttpReplicationTarget("http://example.test", timeout=10**400)


def open_db(path, dim=4, readonly=False):
    return MyceliumDB.open(
        path,
        dim=dim,
        compact=False,
        auto_flush=False,
        log=False,
        fsync=False,
        readonly=readonly,
    )


def start_server(tmp_path, dim=4, api_keys=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    db = open_db(tmp_path / "target.npz", dim=dim)
    api = HttpApiServer(db, api_keys=api_keys)
    api.start()
    return api, db


def remote_target(api, token=None):
    return HttpReplicationTarget(f"http://127.0.0.1:{api.port}", token=token)


def test_http_replication_round_trip(tmp_path):
    source = open_db(tmp_path / "source.npz")
    source.put("a", [1, 0, 0, 0], {"v": 1})
    source.put("b", [0, 1, 0, 0], {"v": 2})
    api, target = start_server(tmp_path, api_keys={"w": "write"})
    target.put("b", [0, 1, 0, 0], {"v": 2})
    target.put("old", [0, 0, 1, 0], {"v": 9})
    remote = remote_target(api, "w")
    try:
        result = replicate(source, remote, batch_size=1)
        assert result["applied_writes"] == 1
        assert result["applied_deletes"] == 1
        assert result["batches"] == 2
        assert result["next_after"] == "old"
        assert sorted(target.keys()) == ["a", "b"]
        assert target.get("a")[1] == {"v": 1}

        again = replicate(source, remote)
        assert again["applied_writes"] == 0
        assert again["applied_deletes"] == 0
        assert again["to_write"] == 0
    finally:
        remote.close()
        api.stop()
        target.close()
        source.close()


def test_http_replication_dry_run_and_keep_extra(tmp_path):
    source = open_db(tmp_path / "source.npz")
    source.put("a", [1, 0, 0, 0], {"v": 1})
    api, target = start_server(tmp_path, api_keys={"w": "write"})
    target.put("old", [0, 0, 1, 0], {"v": 9})
    remote = remote_target(api, "w")
    try:
        dry = replicate(source, remote, dry_run=True)
        assert dry["dry_run"] is True
        assert dry["to_write"] == 1
        assert dry["to_delete"] == 1
        assert dry["applied_writes"] == 0
        assert sorted(target.keys()) == ["old"]

        kept = replicate(source, remote, delete_missing=False)
        assert kept["to_delete"] == 1
        assert kept["applied_deletes"] == 0
        assert sorted(target.keys()) == ["a", "old"]
    finally:
        remote.close()
        api.stop()
        target.close()
        source.close()


def test_http_replication_auth_dim_and_guards(tmp_path):
    source = open_db(tmp_path / "source.npz")
    source.put("a", [1, 0, 0, 0], {"v": 1})
    api, target = start_server(tmp_path, api_keys={"r": "read"})
    remote = remote_target(api, "r")
    try:
        with pytest.raises(ReplicationError) as info:
            replicate(source, remote)
        assert info.value.status == 403
        assert "403" in str(info.value)
        assert target.keys() == []
    finally:
        remote.close()
        api.stop()
        target.close()
        source.close()

    wide_api, wide = start_server(tmp_path / "wide", dim=8, api_keys={"w": "write"})
    source = open_db(tmp_path / "source.npz")
    remote = remote_target(wide_api, "w")
    try:
        with pytest.raises(ValueError, match="dimension"):
            replicate(source, remote)
    finally:
        remote.close()
        wide_api.stop()
        wide.close()
        source.close()

    source = open_db(tmp_path / "source.npz")
    api, target = start_server(tmp_path / "guarded", api_keys={"w": "write"})
    remote = remote_target(api, "w")
    try:
        with pytest.raises(ReplicationConflict, match="count changed"):
            replicate(source, remote, expected_count=5)
        with pytest.raises(ReplicationConflict, match="fit changed"):
            replicate(source, remote, expected_fit_sha256="deadbeef")
        assert target.keys() == []
    finally:
        remote.close()
        api.stop()
        target.close()
        source.close()


def test_http_replication_resume_and_interruption(tmp_path):
    source = open_db(tmp_path / "source.npz")
    for key in ("a", "b", "c"):
        source.put(key, [1, 0, 0, 0], {"v": key})
    api, target = start_server(tmp_path, api_keys={"w": "write"})
    remote = remote_target(api, "w")
    try:
        resumed = replicate(source, remote, start_after="a")
        assert resumed["applied_writes"] == 2
        assert resumed["next_after"] == "c"
        assert sorted(target.keys()) == ["b", "c"]

        target.clear()
        class Flaky:
            def __init__(self, inner):
                self.inner = inner
                self.calls = 0

            @property
            def dim(self):
                return self.inner.dim

            @property
            def space(self):
                return self.inner.space

            @property
            def readonly(self):
                return self.inner.readonly

            def keys(self):
                return self.inner.keys()

            def get(self, key):
                return self.inner.get(key)

            def stats(self):
                return self.inner.stats()

            def write_batch(self, operations):
                self.calls += 1
                if self.calls == 2:
                    raise RuntimeError("boom")
                return self.inner.write_batch(operations)

        flaky = Flaky(remote)
        with pytest.raises(ReplicationError) as info:
            replicate(source, flaky, batch_size=1)
        assert info.value.resume_after == "a"
        assert info.value.applied_writes == 1
        assert sorted(target.keys()) == ["a"]

        retry = replicate(source, remote, start_after=info.value.resume_after)
        assert retry["applied_writes"] == 2
        assert sorted(target.keys()) == ["a", "b", "c"]
    finally:
        remote.close()
        api.stop()
        target.close()
        source.close()


def test_http_records_rejects_a_broken_pagination_cursor():
    class BrokenCursor(HttpReplicationTarget):
        def __init__(self, page):
            super().__init__("http://127.0.0.1:1")
            self.page = page
            self.calls = 0

        def _request(self, method, path, body=None):
            self.calls += 1
            return 200, self.page

    repeated = BrokenCursor(
        {"records": [{"key": "a", "vector": [1, 0, 0, 0], "payload": None}],
         "has_more": True, "next_after": "a"}
    )
    with pytest.raises(ReplicationError, match="repeated pagination cursor"):
        repeated.records()
    assert repeated.calls == 2

    missing = BrokenCursor({"records": [], "has_more": True})
    with pytest.raises(ReplicationError, match="without a usable next_after"):
        missing.records()
    assert missing.calls == 1

    malformed = BrokenCursor({"records": [{"vector": [1, 0, 0, 0]}], "has_more": False})
    with pytest.raises(ReplicationError, match="record without a key"):
        malformed.records()
    assert malformed.calls == 1

    non_boolean = BrokenCursor({"records": [], "has_more": "false"})
    with pytest.raises(ReplicationError, match="non-boolean has_more"):
        non_boolean.records()
    assert non_boolean.calls == 1


def test_http_replication_cli(tmp_path):
    from tests.test_cli import run_json

    source = open_db(tmp_path / "source.npz")
    source.put("a", [1, 0, 0, 0], {"v": 1})
    source.put("b", [0, 1, 0, 0], {"v": 2})
    source.close()
    api, target = start_server(tmp_path, api_keys={"w": "write"})
    token_file = tmp_path / "token"
    token_file.write_text("w\n", encoding="utf-8")
    url = f"http://127.0.0.1:{api.port}"
    try:
        dry = run_json(
            "replicate",
            source.path,
            "--target-url",
            url,
            "--target-token-file",
            token_file,
            "--dry-run",
            cwd=tmp_path,
        )
        assert dry["dry_run"] is True
        assert dry["to_write"] == 2
        assert target.keys() == []

        applied = run_json(
            "replicate",
            source.path,
            "--target-url",
            url,
            "--target-token-file",
            token_file,
            cwd=tmp_path,
        )
        assert applied["applied_writes"] == 2
        assert applied["next_after"] == "b"
        assert sorted(target.keys()) == ["a", "b"]
    finally:
        api.stop()
        target.close()
