"""T44c: local grid task manifest, receipt store, and trusted recompute."""

from __future__ import annotations

import hashlib
import json
import shutil
import socket
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from experiments.lane_grid import GridStore, make_server
from experiments.lane_grid_submit import submit
from experiments.task_manifest import build_task_manifest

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


def _raw_request(host: str, port: int, request: bytes) -> bytes:
    with socket.create_connection((host, port), timeout=5) as connection:
        connection.sendall(request)
        return connection.recv(4096)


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
    assert task["manifest_version"] == "1"
    assert len(task["manifest_sha256"]) == 64


def test_task_manifest_is_content_addressed_and_has_a_kill_switch():
    enabled = build_task_manifest()
    disabled = build_task_manifest(enabled=False)
    assert enabled["enabled"] is True
    assert disabled["enabled"] is False
    assert enabled["manifest_sha256"] != disabled["manifest_sha256"]
    assert len(enabled["manifest_sha256"]) == 64
    body = {key: value for key, value in enabled.items() if key != "manifest_sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(canonical).hexdigest() == enabled["manifest_sha256"]


def test_grid_kill_switch_disables_task_and_submission(tmp_path):
    store = GridStore(tmp_path / "grid", enabled=False)
    server = make_server(store)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        status, task = _request(f"{base}/api/lanes/tasks")
        assert status == 200
        assert task["enabled"] is False
        assert task["manifest_sha256"]

        status, health = _request(f"{base}/health")
        assert status == 200
        assert health["status"] == "disabled"

        status, body = _request(f"{base}/api/lanes/receipt", EXAMPLE.read_bytes())
        assert status == 503
        assert body["status"] == "disabled"
        assert list(store.receipts.iterdir()) == []
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


def test_submit_helper_uses_the_local_grid(grid):
    base, _ = grid
    status, body = submit(
        json.loads(EXAMPLE.read_text(encoding="utf-8")),
        f"{base}/api/lanes/receipt",
    )
    assert status == 200
    assert body["status"] == "verified"


def test_calibration_is_stored_without_changing_the_receipt_id(tmp_path):
    payload = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    plain = GridStore(tmp_path / "plain")
    status, body = plain.submit(payload)
    assert status == 200
    assert body["status"] == "verified"

    calibrated = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    calibrated["calibration"] = {
        "kind": "float32-dot-64x1000",
        "ops": 1000,
        "dim": 64,
        "elapsed_ms": 2.5,
    }
    store = GridStore(tmp_path / "calibrated")
    status, calibrated_body = store.submit(calibrated)
    assert status == 200
    assert calibrated_body["status"] == "verified"
    assert calibrated_body["receipt_id"] == body["receipt_id"]
    stored = json.loads(
        (store.receipts / f"{calibrated_body['receipt_id']}.json").read_text(encoding="utf-8")
    )
    assert stored["calibration"]["elapsed_ms"] == 2.5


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


def test_grid_binds_receipt_to_served_task_and_corpus(grid):
    base, store = grid
    other_task = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    other_task["task_id"] = "someone-elses-task"
    status, body = _request(f"{base}/api/lanes/receipt", json.dumps(other_task).encode())
    assert status == 400
    assert any("task_id" in error for error in body["errors"])

    other_corpus = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    other_corpus["corpus"]["train"] = 1
    status, body = _request(f"{base}/api/lanes/receipt", json.dumps(other_corpus).encode())
    assert status == 400
    assert any("corpus.train" in error for error in body["errors"])

    missing_network = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    missing_network.pop("network")
    status, body = _request(f"{base}/api/lanes/receipt", json.dumps(missing_network).encode())
    assert status == 400
    assert any("network" in error for error in body["errors"])

    mismatched_runs = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    mismatched_runs["corpus"]["runs"] = 1
    status, body = _request(f"{base}/api/lanes/receipt", json.dumps(mismatched_runs).encode())
    assert status == 400
    assert any("corpus.runs" in error for error in body["errors"])

    assert list(store.receipts.iterdir()) == []
    assert list(store.reports.iterdir()) == []


def test_grid_enforces_task_run_cap(grid):
    base, _ = grid
    receipt = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    receipt["runs"] = 11
    receipt["corpus"]["runs"] = 11
    for row in receipt["rows"]:
        row["runs"] = 11
    status, body = _request(f"{base}/api/lanes/receipt", json.dumps(receipt).encode())
    assert status == 400
    assert any("runs must be 1..10" in error for error in body["errors"])


def test_grid_rejects_non_object_json(grid):
    base, _ = grid
    status, body = _request(f"{base}/api/lanes/receipt", b"[]")
    assert status == 400
    assert body["errors"] == ["receipt must be a JSON object"]


@pytest.mark.parametrize("declared", [b"abc", b"-1"])
def test_grid_rejects_invalid_content_length(grid, declared):
    base, _ = grid
    port = int(base.rsplit(":", 1)[1])
    response = _raw_request(
        "127.0.0.1",
        port,
        b"POST /api/lanes/receipt HTTP/1.1\r\nHost: x\r\n"
        b"Content-Type: application/json\r\nContent-Length: "
        + declared
        + b"\r\n\r\n{}",
    )
    assert response.startswith(b"HTTP/1.0 400")
