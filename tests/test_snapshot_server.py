"""Token-scoped MYCS4 snapshot server: ranges, HEAD, ETag, ACL, and CLI."""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from mycelium import SnapshotServer
from mycelium.cli import _parse_snapshot_acl, _parse_snapshots
from mycelium.portable4 import build_snapshot
from mycelium.remote import RemoteSnapshot

ROOT = Path(__file__).resolve().parents[1]


def make_snapshot(tmp_path, name="remote"):
    manifest = {
        "count": 3,
        "dim": 8,
        "code_nbytes": 9,
        "codec": "packed-residual-e8",
    }
    keys = ["alpha", "beta", "gamma"]
    payloads = [{"i": 0}, {"i": 1}, {"i": 2}]
    codes = [bytes([index]) * 9 for index in range(3)]
    path = tmp_path / f"{name}.mycs4"
    path.write_bytes(build_snapshot(manifest, keys, payloads, codes))
    return path, keys, payloads, codes


def request(api, method, path, headers=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{api.port}{path}", method=method, headers=headers or {}
    )
    try:
        with urllib.request.urlopen(req) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_scoped_token_reads_one_record(tmp_path):
    path, keys, payloads, codes = make_snapshot(tmp_path)
    server = SnapshotServer({"remote": path}, token="secret").start()
    try:
        url = f"http://127.0.0.1:{server.port}/v1/snapshots/remote"
        snapshot = RemoteSnapshot.open(url, token="secret")
        key, payload, code = snapshot.record(1)
        assert (key, payload, code) == (keys[1], payloads[1], codes[1])
        assert snapshot.stats()["bytes_read"] < path.stat().st_size

        with pytest.raises(urllib.error.HTTPError) as missing:
            RemoteSnapshot.open(url)
        assert missing.value.code == 401

        with pytest.raises(urllib.error.HTTPError) as wrong:
            RemoteSnapshot.open(url, token="nope")
        assert wrong.value.code == 401
    finally:
        server.stop()


def test_api_key_scope_and_snapshot_acl(tmp_path):
    path, keys, _, _ = make_snapshot(tmp_path)
    server = SnapshotServer(
        {"remote": path},
        token="admin-token",
        api_keys={"reader": "read", "other": "read"},
        snapshot_acl={"reader": {"remote"}},
    ).start()
    try:
        url = f"http://127.0.0.1:{server.port}/v1/snapshots/remote"
        assert RemoteSnapshot.open(url, token="reader").record(0)[0] == keys[0]
        assert RemoteSnapshot.open(url, token="admin-token").record(0)[0] == keys[0]

        status, _, body = request(server, "GET", "/v1/snapshots/remote", bearer("other"))
        assert status == 403
        assert json.loads(body)["error"]["code"] == "42501"

        status, _, _ = request(server, "GET", "/v1/snapshots/remote")
        assert status == 401
    finally:
        server.stop()


def test_head_range_etag_and_if_match(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    data = path.read_bytes()
    server = SnapshotServer({"remote": path}, token="secret").start()
    try:
        status, headers, body = request(
            server, "HEAD", "/v1/snapshots/remote", bearer("secret")
        )
        assert status == 200
        assert body == b""
        assert headers["Content-Length"] == str(len(data))
        assert headers["Accept-Ranges"] == "bytes"
        etag = headers["ETag"]
        assert etag

        status, headers, body = request(
            server, "GET", "/v1/snapshots/remote", {**bearer("secret"), "Range": "bytes=0-63"}
        )
        assert status == 206
        assert body == data[:64]
        assert headers["Content-Range"] == f"bytes 0-63/{len(data)}"
        assert "Content-Range" in headers["Access-Control-Expose-Headers"]

        status, _, _ = request(
            server,
            "GET",
            "/v1/snapshots/remote",
            {**bearer("secret"), "Range": "bytes=0-63", "If-Match": '"stale"'},
        )
        assert status == 412

        status, headers, _ = request(
            server, "GET", "/v1/snapshots/remote", {**bearer("secret"), "Range": "bytes=9999-"}
        )
        assert status == 416
        assert headers["Content-Range"] == f"bytes */{len(data)}"

        status, _, body = request(server, "GET", "/v1/snapshots/remote", bearer("secret"))
        assert status == 200
        assert body == data
    finally:
        server.stop()


def test_unknown_snapshot_and_traversal_are_not_found(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    server = SnapshotServer({"remote": path}, token="secret").start()
    try:
        assert request(server, "GET", "/v1/snapshots/missing", bearer("secret"))[0] == 404
        assert (
            request(server, "GET", "/v1/snapshots/..%2F..%2Fetc%2Fpasswd", bearer("secret"))[0]
            == 404
        )
        assert request(server, "GET", "/v1/snapshots/remote/extra", bearer("secret"))[0] == 404
    finally:
        server.stop()


def test_list_filters_by_acl(tmp_path):
    first, _, _, _ = make_snapshot(tmp_path, "one")
    second, _, _, _ = make_snapshot(tmp_path, "two")
    server = SnapshotServer(
        {"one": first, "two": second},
        token="admin-token",
        api_keys={"reader": "read"},
        snapshot_acl={"reader": {"one"}},
    ).start()
    try:
        status, _, body = request(server, "GET", "/v1/snapshots", bearer("reader"))
        assert status == 200
        assert [entry["name"] for entry in json.loads(body)["snapshots"]] == ["one"]

        status, _, body = request(server, "GET", "/v1/snapshots", bearer("admin-token"))
        assert [entry["name"] for entry in json.loads(body)["snapshots"]] == ["one", "two"]

        status, _, body = request(server, "GET", "/health", bearer("reader"))
        assert status == 200
        assert json.loads(body)["snapshots"] == ["one"]
        assert json.loads(body)["scope"] == "read"
    finally:
        server.stop()


def test_snapshot_server_rejects_bad_configuration(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    with pytest.raises(ValueError, match="at least one snapshot"):
        SnapshotServer({})
    with pytest.raises(ValueError, match="invalid snapshot name"):
        SnapshotServer({"../escape": path})
    with pytest.raises(ValueError, match="does not exist"):
        SnapshotServer({"missing": tmp_path / "nope.mycs4"})
    with pytest.raises(ValueError, match="unknown API key scope"):
        SnapshotServer({"remote": path}, api_keys={"key": "owner"})
    with pytest.raises(ValueError, match="unknown snapshots"):
        SnapshotServer({"remote": path}, snapshot_acl={"key": {"other"}})


def test_cli_remote_record_uses_token_env_and_file(tmp_path):
    path, keys, _, _ = make_snapshot(tmp_path)
    server = SnapshotServer({"remote": path}, token="secret").start()
    url = f"http://127.0.0.1:{server.port}/v1/snapshots/remote"
    env = dict(os.environ, PYTHONPATH=str(ROOT), MY_TEST_TOKEN="secret")
    token_file = tmp_path / "token.txt"
    token_file.write_text("secret\n", encoding="utf-8")
    try:
        by_env = subprocess.run(
            [
                sys.executable,
                "-m",
                "mycelium",
                "remote-record",
                url,
                "1",
                "--token-env",
                "MY_TEST_TOKEN",
                "--json",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        assert by_env.returncode == 0, by_env.stderr
        assert json.loads(by_env.stdout)["key"] == keys[1]

        by_file = subprocess.run(
            [
                sys.executable,
                "-m",
                "mycelium",
                "remote-info",
                url,
                "--token-file",
                str(token_file),
                "--json",
            ],
            cwd=ROOT,
            env=dict(os.environ, PYTHONPATH=str(ROOT)),
            capture_output=True,
            text=True,
        )
        assert by_file.returncode == 0, by_file.stderr
        assert json.loads(by_file.stdout)["count"] == 3
    finally:
        server.stop()


def test_non_ascii_authorization_is_rejected_without_a_crash(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    server = SnapshotServer({"remote": path}, token="secret").start()
    try:
        status, _, body = request(
            server, "GET", "/health", {"Authorization": "Bearer \u00e9"}
        )
        assert status == 401
        assert json.loads(body)["error"]["code"] == "401"
    finally:
        server.stop()


def test_snapshot_acl_names_must_not_be_a_string(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    with pytest.raises(ValueError, match="iterable"):
        SnapshotServer({"remote": path}, snapshot_acl={"reader": "remote"})
    with pytest.raises(ValueError, match="strings"):
        SnapshotServer({"remote": path}, snapshot_acl={"reader": [1]})
    with pytest.raises(ValueError, match="tokens"):
        SnapshotServer({"remote": path}, snapshot_acl={"": {"remote"}})


def test_stop_before_start_closes_without_waiting(tmp_path):
    path, _, _, _ = make_snapshot(tmp_path)
    server = SnapshotServer({"remote": path}, token="secret")
    server.stop()
    server.stop()


def test_cli_snapshot_parsers(tmp_path):
    first, _, _, _ = make_snapshot(tmp_path, "one")
    second, _, _, _ = make_snapshot(tmp_path, "two")
    parsed = _parse_snapshots([f"custom={first}"], str(tmp_path))
    assert parsed["custom"] == str(first)
    assert parsed["one"] == str(first)
    assert parsed["two"] == str(second)
    assert _parse_snapshot_acl(["reader=one,two", "other=one"]) == {
        "reader": {"one", "two"},
        "other": {"one"},
    }
    with pytest.raises(Exception):
        _parse_snapshots([], None)
    with pytest.raises(Exception):
        _parse_snapshots(["no-separator"], None)
