"""T63 receipt: prefix deletion and Node parity."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/prefix_delete_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_prefix_delete_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-prefix-delete-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["python"]["keys"] == ["doc-2", "docx", "other"]
    assert receipt["python"]["wal_op"] == "delete_many"
    assert receipt["node"]["scan_keys"] == ["doc-2", "docx", "other"]
    assert receipt["node"]["count"] == 0


@pytest.mark.skipif(
    shutil.which("node") is None or shutil.which("python3") is None,
    reason="node and python are required to reproduce the receipt",
)
def test_prefix_delete_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.prefix_delete_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    fields = ("schema", "dim", "checks", "python", "node")
    for field in fields:
        assert actual[field] == expected[field], field
