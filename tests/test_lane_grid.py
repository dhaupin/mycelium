"""T44c: local grid task manifest, receipt store, and trusted recompute."""

from __future__ import annotations

import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from experiments.lane_grid import GridStore, make_server
from experiments.lane_grid_submit import submit

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "labs/data/browser_receipt_example.json"


def _request(url: str, data: bytes | None = None, content_type: str = "application/json"):
    headers = {"content-type": content_type} if data is not None else {}
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


@pytest.fixture()
def grid(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    store = GridStore(tmp_path / "grid")
    server = make_server(store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", store
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_task_manifest_is_data_only(grid):
    base, _ = grid
    status, task = _request(f"{base}/api/lanes/tasks")
    assert status == 200
    assert task["schema"] == "mycelium-lane-task@1"
    assert task["enabled"] is True
    assert task["network"] is False
    assert task["verification"] == "trusted-local"
    assert len(task["lanes"]) == 56
    assert task["runs"] == {"min": 1, "max": 10}


def test_submit_helper_uses_the_local_grid(grid):
    base, _ = grid
    status, body = submit(
        json.loads(EXAMPLE.read_text(encoding="utf-8")),
        f"{base}/api/lanes/receipt",
    )
    assert status == 200
    assert body["status"] == "verified"


def test_receipt_is_stored_and_verified(grid):
    base, store = grid
    payload = EXAMPLE.read_bytes()
    status, body = _request(f"{base}/api/lanes/receipt", payload)
    assert status == 200
    assert body["status"] == "verified"
    assert body["verification"]["verified"] is True
    assert body["verification"]["lanes_checked"] == 2
    receipt_id = body["receipt_id"]
    assert (store.receipts / f"{receipt_id}.json").exists()
    assert (store.reports / f"{receipt_id}.json").exists()

    status, duplicate = _request(f"{base}/api/lanes/receipt", payload)
    assert status == 200
    assert duplicate["receipt_id"] == receipt_id
    assert duplicate["duplicate"] is True

    status, listing = _request(f"{base}/api/lanes/receipts")
    assert status == 200
    assert listing["count"] == 1
    assert listing["receipts"][0]["verified"] is True


def test_tampered_receipt_is_rejected_and_stored(grid):
    base, _ = grid
    receipt = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    receipt["rows"][0]["mse"] *= 1.1
    status, body = _request(
        f"{base}/api/lanes/receipt", json.dumps(receipt).encode()
    )
    assert status == 422
    assert body["status"] == "rejected"
    assert body["verification"]["verified"] is False
    assert any("mse" in error for error in body["verification"]["errors"])


def test_grid_rejects_bad_content_type_and_oversized_body(grid):
    base, _ = grid
    status, _ = _request(f"{base}/api/lanes/receipt", b"{}", content_type="text/plain")
    assert status == 415
    status, _ = _request(f"{base}/api/lanes/receipt", b"{" + b"0" * (256 * 1024) + b"}")
    assert status == 413
