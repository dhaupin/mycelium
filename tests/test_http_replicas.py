"""Multi-process HTTP replica tests."""

from __future__ import annotations

import json
import socket
import sys
import urllib.request

import pytest

from mycelium import MyceliumDB, SearchCalibration
from mycelium_ext.connectors.http_replicas import HttpReplicaCluster

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not hasattr(socket, "SO_REUSEPORT"),
    reason="SO_REUSEPORT replicas are POSIX-only",
)


def _snapshot(tmp_path):
    path = tmp_path / "replicas.db"
    with MyceliumDB(path, dim=4) as db:
        db.put_many(
            ["a", "b", "c"],
            [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]],
        )
        db.flush()
    return path


def _e8_snapshot(tmp_path):
    path = tmp_path / "replicas-e8.db"
    with MyceliumDB(
        path,
        dim=8,
        index="e8ivf",
        compact=True,
        nlist=2,
        nprobe=1,
        candidates=4,
        persist_index=False,
    ) as db:
        db.put_many(
            [f"e{index}" for index in range(20)],
            [[index / 20 + offset / 100 for offset in range(8)] for index in range(20)],
        )
        db.flush()
    return path


def _service_snapshot(tmp_path):
    path = tmp_path / "replicas-service.db"
    with MyceliumDB(
        path,
        dim=8,
        index="e8ivf",
        compact=True,
        nlist=100,
        nprobe=10,
        candidates=300,
        persist_index=False,
    ) as db:
        db.put_many(
            [f"s{index}" for index in range(250)],
            [[index / 250 + offset / 100 for offset in range(8)] for index in range(250)],
        )
        db.flush()
    return path


def _get(port, path):
    with urllib.request.urlopen(
        f"http://127.0.0.1:{port}{path}", timeout=3
    ) as response:
        return response.status, response.read().decode("utf-8")


def test_replicas_serve_one_readonly_snapshot(tmp_path):
    cluster = HttpReplicaCluster(_snapshot(tmp_path), workers=2, port=0)
    try:
        cluster.start()
        assert len(cluster.worker_pids) == 2
        worker_ids = set()
        for _ in range(20):
            status, raw = _get(cluster.port, "/health")
            assert status == 200
            body = json.loads(raw)
            assert body["count"] == 3
            assert body["readonly"] is True
            assert body["concurrent_reads"] is True
            worker_ids.add(body["worker_id"])
        assert worker_ids <= {0, 1}
        assert worker_ids
    finally:
        cluster.stop()


def test_replicas_preload_the_snapshot_before_fork(tmp_path):
    cluster = HttpReplicaCluster(
        _snapshot(tmp_path), workers=2, port=0, preload=True
    )
    try:
        cluster.start()
        assert cluster.preloaded is True
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        assert json.loads(raw)["count"] == 3
    finally:
        cluster.stop()
    assert cluster.preloaded is False


def test_replicas_can_open_a_snapshot_per_worker(tmp_path):
    cluster = HttpReplicaCluster(
        _snapshot(tmp_path), workers=2, port=0, preload=False
    )
    try:
        cluster.start()
        assert cluster.preloaded is False
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        assert json.loads(raw)["count"] == 3
    finally:
        cluster.stop()


def test_replicas_apply_automatic_service_defaults(tmp_path):
    cluster = HttpReplicaCluster(
        _service_snapshot(tmp_path), workers=2, port=0, max_concurrent=4
    )
    try:
        cluster.start()
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        index = json.loads(raw)["index"]
        assert index["nprobe"] == 5
        assert index["candidates"] == 150
    finally:
        cluster.stop()


def test_replicas_keep_stored_settings_for_one_request_or_opt_out(tmp_path):
    cluster = HttpReplicaCluster(
        _service_snapshot(tmp_path), workers=2, port=0, max_concurrent=1
    )
    try:
        cluster.start()
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        index = json.loads(raw)["index"]
        assert index["nprobe"] == 10
        assert index["candidates"] == 300
    finally:
        cluster.stop()
    cluster = HttpReplicaCluster(
        _service_snapshot(tmp_path),
        workers=2,
        port=0,
        max_concurrent=4,
        service_defaults=False,
    )
    try:
        cluster.start()
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        index = json.loads(raw)["index"]
        assert index["nprobe"] == 10
        assert index["candidates"] == 300
    finally:
        cluster.stop()


def test_replicas_apply_index_overrides(tmp_path):
    cluster = HttpReplicaCluster(
        _snapshot(tmp_path), workers=2, port=0, nprobe=3, candidates=5
    )
    try:
        cluster.start()
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        index = json.loads(raw)["index"]
        assert index["name"] == "flat"
        assert index["nprobe"] == 3
        assert index["candidates"] == 5
    finally:
        cluster.stop()


def test_replicas_share_a_calibration_receipt(tmp_path):
    calibration = SearchCalibration.from_receipt(
        {
            "schema": "mycelium-search-perf@1",
            "index": "e8ivf",
            "corpus": {"name": "replicas", "dim": 8, "count": 20},
            "rows": [
                {
                    "plan": {"kind": "fixed", "nprobe": 1, "candidates": 4},
                    "recall_at_10": 0.9,
                    "p50_ms": 0.1,
                    "p99_ms": 0.2,
                    "qps": 1000,
                }
            ],
        }
    )
    cluster = HttpReplicaCluster(
        _e8_snapshot(tmp_path), workers=2, port=0, calibration=calibration
    )
    try:
        cluster.start()
        status, raw = _get(cluster.port, "/health")
        assert status == 200
        assert json.loads(raw)["calibration"]["rows"] == 1
    finally:
        cluster.stop()


def test_replicas_require_a_flushed_snapshot(tmp_path):
    path = _snapshot(tmp_path)
    wal = path.with_name(path.name + ".wal")
    wal.write_bytes(b"pending")
    with pytest.raises(ValueError, match="flushed snapshot"):
        HttpReplicaCluster(path, workers=2, port=0)


def test_replicas_reject_single_worker(tmp_path):
    with pytest.raises(ValueError, match="at least 2"):
        HttpReplicaCluster(_snapshot(tmp_path), workers=1, port=0)
