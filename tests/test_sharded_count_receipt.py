"""T73 receipt: bounded counts across local and portable shards."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/sharded_count_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_sharded_count_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-sharded-count-receipt@1"
    assert all(receipt["checks"].values())
    expected = {"all": 10, "prefix": 1, "range": 3, "filtered": 3, "combined": 4}
    assert receipt["expected"] == expected
    assert receipt["python"] == expected
    assert receipt["node"] == expected
    assert receipt["portable"] == expected


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_sharded_count_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.sharded_count_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "shards", "checks", "expected", "python", "node", "portable"):
        assert actual[field] == expected[field], field
