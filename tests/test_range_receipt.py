"""T70 receipt: key-range scans and deletes across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/range_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_range_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-range-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["python"]["deleted"] == 2
    assert receipt["python"]["keys"] == ["a", "d", "e"]
    assert receipt["python"]["scan_before_d"] == ["a"]
    assert receipt["python"]["wal_keys"] == ["b", "c"]
    assert receipt["node"]["scan"] == ["d"]
    assert receipt["node"]["keys"] == ["a"]
    assert receipt["import"]["keys"] == ["a"]


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_range_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.range_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "python", "node", "import"):
        assert actual[field] == expected[field], field
