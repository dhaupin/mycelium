"""T61 receipt: Node MYCS3 writes match Python imports."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/node_write_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_node_write_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-node-write-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["node_scan"]["keys"] == ["a", "e"]
    assert receipt["python_import"]["keys"] == ["a", "e"]
    assert receipt["python_import"]["payloads"] == {
        "a": {"state": "ready"},
        "e": {"state": "draft"},
    }


@pytest.mark.skipif(
    shutil.which("python3") is None,
    reason="python is required to reproduce the receipt",
)
def test_node_write_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.node_write_receipt",
            "--output",
            str(output),
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    fields = ("schema", "dim", "checks", "node_scan", "python_import")
    for field in fields:
        assert actual[field] == expected[field], field
