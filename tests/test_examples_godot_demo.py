"""G7 gate: the Godot demo reads a MYCS4 pack over HTTP Range.

Skips when no Godot binary is available. Set ``MYCELIUM_GODOT_BIN`` to pin one
(the demo needs 4.7.x); otherwise ``godot`` on PATH is used.
"""

import importlib.util
import json
import os
import shutil
import struct
import subprocess
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from mycelium import portable4

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples" / "godot"
GODOT = os.environ.get("MYCELIUM_GODOT_BIN") or shutil.which("godot")


def _load(name):
    spec = importlib.util.spec_from_file_location(
        "g7_" + name, EXAMPLES / (name + ".py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _serve(path):
    serve = _load("serve")
    handler = type("Handler", (serve.RangeHandler,), {"file_path": path})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def _demo(url, world, receipt_path, playtests=2, chain=8):
    return subprocess.run(
        [
            GODOT,
            "--headless",
            "--path",
            str(EXAMPLES),
            "--script",
            "res://demo.gd",
            "--",
            "--pack=" + url,
            "--world=" + world,
            "--playtests=%d" % playtests,
            "--chain=%d" % chain,
            "--out=" + str(receipt_path),
        ],
        capture_output=True,
        text=True,
        timeout=300,
    )


# Needs Godot 4.7.x; skipped unless MYCELIUM_GODOT_BIN is set or godot is on PATH.
@pytest.mark.skipif(not GODOT, reason="godot is not available (set MYCELIUM_GODOT_BIN)")
def test_godot_demo_reads_the_pack_over_ranges(tmp_path):
    pack, _manifest = _load("make_pack").build(
        tmp_path / "snapshot.mycs", ticks=40, world="demo"
    )
    server = _serve(pack)
    try:
        url = "http://127.0.0.1:%d/snapshot.mycs" % server.server_address[1]
        receipt_path = tmp_path / "receipt.json"
        result = _demo(url, "demo", receipt_path)
        assert result.returncode == 0, result.stdout + result.stderr
        receipt = json.loads(receipt_path.read_text())
    finally:
        server.shutdown()
        server.server_close()
    assert receipt["ok"] is True, receipt
    assert receipt["chain"]["ok"] is True
    assert receipt["chain"]["checked"] >= 1
    assert all(branch["restored"] for branch in receipt["branches"])
    assert receipt["bytes_read"] < receipt["file_size"]
    assert 0 < receipt["head_record_bytes"] < receipt["file_size"]


# Needs Godot 4.7.x; skipped unless MYCELIUM_GODOT_BIN is set or godot is on PATH.
@pytest.mark.skipif(not GODOT, reason="godot is not available (set MYCELIUM_GODOT_BIN)")
def test_godot_demo_refuses_a_tampered_payload(tmp_path):
    pack, _manifest = _load("make_pack").build(
        tmp_path / "snapshot.mycs", ticks=40, world="demo"
    )
    data = bytearray(pack.read_bytes())
    header = portable4.read_header(bytes(data))
    index = header.section(portable4.SECTION_RECORD_INDEX)
    keys = header.section(portable4.SECTION_KEY_BLOB)
    payload = header.section(portable4.SECTION_PAYLOAD_BLOB)
    head_key = "world:demo:tick:%016d" % 39
    start = None
    for item in range(index.length // 16 - 1):
        pair = struct.unpack_from("<QQQQ", data, index.offset + item * 16)
        key = bytes(data[keys.offset + pair[0] : keys.offset + pair[2]]).decode()
        if key == head_key:
            start = payload.offset + pair[1]
            break
    assert start is not None, "head tick is not in the pack"
    data[start + 40] ^= 0x01
    pack.write_bytes(bytes(data))
    server = _serve(pack)
    try:
        url = "http://127.0.0.1:%d/snapshot.mycs" % server.server_address[1]
        receipt_path = tmp_path / "receipt.json"
        result = _demo(url, "demo", receipt_path, playtests=1, chain=1)
        receipt = json.loads(receipt_path.read_text())
    finally:
        server.shutdown()
        server.server_close()
    assert result.returncode != 0
    assert receipt["ok"] is False
