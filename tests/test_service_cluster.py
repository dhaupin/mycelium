"""Cluster service SLO harness tests."""

import os
import socket

import pytest

from experiments.service_cluster import run_cluster_slo
from experiments.service_contract import validate_result

POSIX_REUSEPORT = os.name == "posix" and hasattr(socket, "SO_REUSEPORT")


@pytest.mark.skipif(not POSIX_REUSEPORT, reason="needs POSIX SO_REUSEPORT")
def test_cluster_slo_measures_forked_workers(tmp_path):
    receipt = run_cluster_slo(
        count=200,
        dim=8,
        queries=8,
        k=5,
        concurrency=[1, 2],
        workers=2,
        max_concurrent=2,
        warmup=1,
        seed=7,
        db_path=tmp_path / "cluster.npz",
    )
    assert receipt["schema"] == "mycelium-service-slo@1"
    assert receipt["server"]["workers"] == 2
    assert receipt["server"]["mode"] == "forked-workers"
    assert [level["concurrency"] for level in receipt["levels"]] == [1, 2]
    assert all(level["errors"] == 0 for level in receipt["levels"])
    assert all(level["recall_at_k"] == 1.0 for level in receipt["levels"])
    validate_result(receipt)
