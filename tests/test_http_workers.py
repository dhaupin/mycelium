"""Integration tests for forked read-only HTTP workers."""

import json
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from mycelium import MyceliumDB

ROOT = Path(__file__).resolve().parent.parent
POSIX_REUSEPORT = os.name == "posix" and hasattr(socket, "SO_REUSEPORT")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _make_db(path: Path) -> None:
    db = MyceliumDB.open(
        path, dim=4, compact=False, auto_flush=False, log=False, fsync=False
    )
    db.put_many(
        [f"v{index}" for index in range(8)],
        [[1, 0, 0, 0]] + [[0, 1, 0, 0]] * 7,
        [{"index": index} for index in range(8)],
    )
    db.flush()
    db.close()


def _wait_ready(url: str, process: subprocess.Popen, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            stderr = process.stderr.read() if process.stderr else ""
            raise AssertionError(f"server exited early: {stderr}")
        try:
            with urllib.request.urlopen(f"{url}/health", timeout=1.0) as response:
                return json.loads(response.read())
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(0.1)
    raise AssertionError("server did not become ready")


def _post(url: str, vector, k: int):
    request = urllib.request.Request(
        f"{url}/v1/collections/documents/search",
        data=json.dumps({"vector": vector, "k": k}).encode("utf-8"),
        method="POST",
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, json.loads(response.read())


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    if process.poll() is None:
        process.wait(timeout=5)


@pytest.mark.skipif(not POSIX_REUSEPORT, reason="needs POSIX SO_REUSEPORT")
def test_forked_workers_serve_concurrent_searches(tmp_path):
    path = tmp_path / "cluster.npz"
    _make_db(path)
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mycelium",
            "serve-http",
            str(path),
            "--read-only",
            "--workers",
            "2",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--max-concurrent",
            "16",
            "--warm-index",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        health = _wait_ready(url, process)
        assert health["ok"] is True
        assert health["readonly"] is True

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(lambda _: _post(url, [1, 0, 0, 0], 2), range(16))
            )
        assert all(status == 200 for status, _ in results)
        assert all(body["matches"][0]["key"] == "v0" for _, body in results)
    finally:
        _stop(process)
    stderr = process.stderr.read() if process.stderr else ""
    assert "Traceback" not in stderr


@pytest.mark.skipif(not POSIX_REUSEPORT, reason="needs POSIX")
def test_single_read_only_worker_handles_concurrent_connections(tmp_path):
    path = tmp_path / "single.npz"
    _make_db(path)
    port = _free_port()
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mycelium",
            "serve-http",
            str(path),
            "--read-only",
            "--workers",
            "1",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--max-concurrent",
            "32",
            "--warm-index",
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    url = f"http://127.0.0.1:{port}"
    try:
        _wait_ready(url, process)
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(
                pool.map(lambda _: _post(url, [1, 0, 0, 0], 2), range(32))
            )
        assert all(status == 200 for status, _ in results)
    finally:
        _stop(process)
    stderr = process.stderr.read() if process.stderr else ""
    assert "Traceback" not in stderr


@pytest.mark.skipif(not POSIX_REUSEPORT, reason="needs POSIX SO_REUSEPORT")
def test_workers_require_read_only(tmp_path):
    path = tmp_path / "writable.npz"
    _make_db(path)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "mycelium",
            "serve-http",
            str(path),
            "--workers",
            "2",
            "--port",
            str(_free_port()),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode != 0
    assert "--workers >1 requires --read-only" in result.stderr
