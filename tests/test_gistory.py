"""Tests for the Python Gistory transport and the colony CLI path."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

pytest.importorskip("cryptography")

from mycelium import cli
from mycelium.colony import add_device, empty_colony
from mycelium.gistory import (
    GistoryClient,
    GistoryError,
    decrypt_payload,
    default_relay,
    derive_key,
    encrypt_payload,
    pairing_token,
    parse_pairing_token,
)


class Relay:
    """A tiny in-process stand-in for the Gistory relay."""

    def __init__(self, write_secret: str):
        self.write_secret = write_secret
        self.blobs: list[dict] = []
        self.seq = 0
        self.roster: dict[str, str] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, code: int, payload: dict):
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                if self.path == "/sync/handshake":
                    authed = body.get("writeSecret") == outer.write_secret
                    if authed:
                        outer.roster[body["deviceId"]] = body.get("deviceName", "")
                    self._send(
                        200,
                        {
                            "serverSeq": outer.seq,
                            "version": 1,
                            "writeAuth": authed,
                            "devices": [
                                {"id": key, "name": value, "lastSeen": 0}
                                for key, value in outer.roster.items()
                            ]
                            if authed
                            else [],
                        },
                    )
                    return
                if self.path == "/sync/push":
                    if body.get("writeSecret") != outer.write_secret:
                        self._send(403, {"error": "write secret"})
                        return
                    outer.seq += 1
                    outer.blobs.append(
                        {
                            "seq": outer.seq,
                            "deviceId": body["deviceId"],
                            "data": body["data"],
                        }
                    )
                    self._send(200, {"seq": outer.seq, "serverSeq": outer.seq})
                    return
                self._send(404, {})

            def do_GET(self):
                parsed = urlparse(self.path)
                query = parse_qs(parsed.query)
                if parsed.path == "/sync/pull":
                    since = int(query.get("since", ["0"])[0])
                    device = query.get("deviceId", [""])[0]
                    rows = [
                        blob
                        for blob in outer.blobs
                        if blob["seq"] > since and blob["deviceId"] != device
                    ]
                    self._send(200, {"blobs": rows, "serverSeq": outer.seq})
                    return
                if parsed.path == "/sync/status":
                    authed = (
                        self.headers.get("X-Gistry-Write-Secret")
                        == outer.write_secret
                    )
                    self._send(
                        200,
                        {
                            "serverSeq": outer.seq,
                            "version": 1,
                            "devices": [
                                {"id": key, "name": value, "lastSeen": 0}
                                for key, value in outer.roster.items()
                            ]
                            if authed
                            else [],
                        },
                    )
                    return
                self._send(404, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def relay():
    server = Relay("s" * 43)
    yield server
    server.close()


def test_payload_roundtrip_keeps_unicode():
    key = derive_key("correct horse", "chain-1234")
    payload = encrypt_payload({"text": "café", "values": list(range(50))}, key)
    assert "." in payload
    assert decrypt_payload(payload, key) == {"text": "café", "values": list(range(50))}


def test_ciphertext_does_not_authenticate_with_another_key():
    payload = encrypt_payload({"a": 1}, derive_key("one", "chain-1234"))
    with pytest.raises(GistoryError):
        decrypt_payload(payload, derive_key("two", "chain-1234"))


def test_pairing_token_roundtrip():
    token = pairing_token("chain-1234", "s" * 43)
    pairing = parse_pairing_token(token)
    assert pairing.chain_id == "chain-1234"
    assert pairing.write_secret == "s" * 43
    # The browser parser is case-insensitive; the Python parser must match it.
    assert parse_pairing_token("gs1-" + token[4:]) == pairing
    with pytest.raises(GistoryError):
        parse_pairing_token("GS1-short")


def test_two_devices_exchange_a_colony_state(relay):
    chain = "chain-1234"
    key = derive_key("pw", chain)
    a = GistoryClient(
        relay=relay.url,
        chain_id=chain,
        write_secret="s" * 43,
        device_id="hypha-a",
        device_name="hypha-a",
        key=key,
    )
    b = GistoryClient(
        relay=relay.url,
        chain_id=chain,
        write_secret="s" * 43,
        device_id="hypha-b",
        device_name="hypha-b",
        key=key,
    )
    a.handshake()
    b.handshake()
    state = add_device(empty_colony(), device_id="hypha-a", name="hypha-a")
    a.push(state)
    pulled = b.pull()
    assert len(pulled["records"]) == 1
    assert pulled["records"][0]["data"]["devices"]["hypha-a"]["name"] == "hypha-a"
    assert a.pull()["records"] == []
    own = a.pull(include_self=True)["records"]
    assert len(own) == 1
    assert own[0]["deviceId"] == "hypha-a"
    assert [row["id"] for row in b.status()["devices"]] == ["hypha-a", "hypha-b"]


def test_wrong_write_secret_is_refused(relay):
    chain = "chain-1234"
    client = GistoryClient(
        relay=relay.url,
        chain_id=chain,
        write_secret="w" * 43,
        device_id="hypha-a",
        device_name="hypha-a",
        passphrase="pw",
    )
    with pytest.raises(GistoryError):
        client.push(empty_colony())


def test_forage_cli_join_and_status(relay, monkeypatch):
    chain = "chain-1234"
    monkeypatch.setenv("MYCELIUM_FORAGE_TOKEN", pairing_token(chain, "s" * 43))
    monkeypatch.setenv("MYCELIUM_FORAGE_PASSPHRASE", "pw")
    args = cli.build_parser().parse_args(
        ["forage", "join", "--relay", relay.url, "--device", "hypha-a", "--device-name", "hypha-a"]
    )
    joined = args.handler(args)
    assert joined["chain"] == chain
    assert joined["devices"] == 1
    args = cli.build_parser().parse_args(
        ["forage", "status", "--relay", relay.url, "--device", "hypha-b", "--device-name", "hypha-b"]
    )
    status = args.handler(args)
    assert status["chain"] == chain
    assert status["pulled"] == 1


FORAY = {
    "schema": "mycelium-foray@1",
    "foray": "claim-test",
    "project": "mycelium-db",
    "corpus": {
        "profile": "fixed-64",
        "hash": "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1",
    },
    "pins": {"code": "9814c70f", "code_version": "0.5.0", "harness": "1"},
    "grid": {
        "kernel": ["e8"],
        "dim": [64],
        "base_bits": [6],
        "residual_bits": [5, 6],
        "block": [0],
        "fit": ["per-block-center-scale"],
    },
}


def test_forage_cli_publishes_from_the_foray_root(relay, monkeypatch, tmp_path):
    chain = "chain-1234"
    monkeypatch.setenv("MYCELIUM_FORAGE_TOKEN", pairing_token(chain, "s" * 43))
    monkeypatch.setenv("MYCELIUM_FORAGE_PASSPHRASE", "pw")
    foray = tmp_path / "foray.json"
    foray.write_text(json.dumps(FORAY))
    out = tmp_path / "out"
    args = cli.build_parser().parse_args(
        [
            "forage",
            "run",
            str(foray),
            "--out",
            str(out),
            "--max-units",
            "1",
            "--device",
            "hypha-a",
        ]
    )
    assert args.handler(args)["written"] == 1
    args = cli.build_parser().parse_args(
        [
            "forage",
            "publish",
            str(out),
            "--relay",
            relay.url,
            "--device",
            "hypha-a",
            "--device-name",
            "hypha-a",
        ]
    )
    published = args.handler(args)
    assert published["published"] == 1
    assert published["receipts"] == 1

    args = cli.build_parser().parse_args(
        [
            "forage",
            "status",
            "--relay",
            relay.url,
            "--device",
            "hypha-b",
            "--device-name",
            "hypha-b",
        ]
    )
    assert args.handler(args)["receipts"] == 1


def test_same_device_claim_sees_its_own_live_lease(relay, monkeypatch, tmp_path):
    chain = "chain-1234"
    monkeypatch.setenv("MYCELIUM_FORAGE_TOKEN", pairing_token(chain, "s" * 43))
    monkeypatch.setenv("MYCELIUM_FORAGE_PASSPHRASE", "pw")
    foray = tmp_path / "foray.json"
    foray.write_text(json.dumps(FORAY))

    def claim():
        args = cli.build_parser().parse_args(
            [
                "forage",
                "claim",
                str(foray),
                "--count",
                "1",
                "--relay",
                relay.url,
                "--device",
                "hypha-a",
                "--device-name",
                "hypha-a",
            ]
        )
        return args.handler(args)

    first = claim()
    second = claim()
    assert len(first["claimed"]) == 1
    assert len(second["claimed"]) == 1
    assert first["claimed"] != second["claimed"]


def test_two_devices_claim_different_shards(relay, monkeypatch, tmp_path):
    chain = "chain-1234"
    monkeypatch.setenv("MYCELIUM_FORAGE_TOKEN", pairing_token(chain, "s" * 43))
    monkeypatch.setenv("MYCELIUM_FORAGE_PASSPHRASE", "pw")
    foray = tmp_path / "foray.json"
    foray.write_text(json.dumps(FORAY))

    def run(device, action, *extra):
        argv = ["forage", action]
        if action == "claim":
            argv.append(str(foray))
        argv.extend(
            [
                *extra,
                "--relay",
                relay.url,
                "--device",
                device,
                "--device-name",
                device,
            ]
        )
        args = cli.build_parser().parse_args(argv)
        return args.handler(args)

    assert run("hypha-a", "join")["devices"] == 1
    first = run("hypha-a", "claim")
    assert len(first["claimed"]) == 1
    assert run("hypha-b", "join")["devices"] == 2
    second = run("hypha-b", "claim")
    assert len(second["claimed"]) == 1
    assert second["claimed"][0] != first["claimed"][0]


def test_default_relay_uses_environment(monkeypatch):
    monkeypatch.delenv("MYCELIUM_FORAGE_RELAY", raising=False)
    assert default_relay() == "https://gistory.creadev.org"
    monkeypatch.setenv("MYCELIUM_FORAGE_RELAY", "https://mycelium-sync.creadev.org/")
    assert default_relay() == "https://mycelium-sync.creadev.org"

def test_forage_symbiont_cli_uses_a_separate_compute_chain(relay, monkeypatch, tmp_path):
    from mycelium.lane_lab import build_profile

    chain = "compute-1234"
    monkeypatch.setenv("MYCELIUM_SYMBIONT_TOKEN", pairing_token(chain, "s" * 43))
    monkeypatch.setenv("MYCELIUM_SYMBIONT_PASSPHRASE", "pw")
    foray = {
        "schema": "mycelium-foray@1",
        "foray": "symbiont-transport-test",
        "project": "mycelium-db",
        "corpus": {
            "profile": "fixed-64",
            "hash": build_profile("fixed-64")["hash"],
        },
        "pins": {"code": "test", "harness": "1"},
        "grid": {
            "kernel": ["e8"],
            "dim": [64],
            "base_bits": [6],
            "residual_bits": [5],
            "block": [0],
            "fit": ["per-block-center-scale"],
        },
    }
    path = tmp_path / "foray.json"
    path.write_text(json.dumps(foray))
    args = cli.build_parser().parse_args(
        [
            "forage",
            "symbiont",
            str(path),
            "--out",
            str(tmp_path / "out"),
            "--relay",
            relay.url,
            "--share",
            "100",
            "--max-units",
            "1",
            "--once",
            "--always",
        ]
    )
    report = args.handler(args)
    assert report["units"] == 1
    assert report["published"] == 1
    assert len(report["claimed"]) == 1
    assert len(relay.blobs) == 2
    key = derive_key("pw", chain)
    last = decrypt_payload(relay.blobs[-1]["data"], key)
    assert len(last["receipts"]) == 1
    assert list(last["devices"]) == [report["device"]]

