"""T65 receipt: atomic mixed batches across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/write_batch_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_write_batch_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-write-batch-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["payloads"] == {"a": {"v": 9}, "c": {"v": 3}}
    assert receipt["wal"] == {"op": "batch", "items": ["put", "delete", "delete", "put"]}
    assert receipt["node"]["payloads"] == {"a": {"v": 9}, "d": {"node": True}}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_write_batch_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.write_batch_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "count", "payloads", "wal", "node"):
        assert actual[field] == expected[field], field
