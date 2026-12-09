"""T56: committed filter receipt and reproducibility check."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/filter_receipt.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_committed_filter_receipt_is_consistent():
    data = _load(RECEIPT)
    assert data["schema"] == "mycelium-filter-receipt@1"
    assert data["dim"] == 64
    assert data["count"] == 128
    assert data["k"] == 5
    assert all(data["checks"].values())
    assert data["api"]["keys"] == data["python_cli"]["keys"]
    assert data["api"]["keys"] == data["node_single"]["keys"]
    assert data["api"]["buckets"] == [1] * 5
    assert data["node_sharded"]["kind"] == "sharded"
    assert data["node_sharded"]["where"] == {"bucket": 2}


@pytest.mark.skipif(shutil.which("node") is None, reason="node runtime is unavailable")
def test_filter_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.filter_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    fields = ("schema", "dim", "count", "k", "where", "api", "python_cli", "node_single", "checks")
    for field in fields:
        assert actual[field] == expected[field], field
    assert actual["node_sharded"]["keys"] == expected["node_sharded"]["keys"]
    assert actual["node_sharded"]["where"] == expected["node_sharded"]["where"]
