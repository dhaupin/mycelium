"""T72 receipt: bounded counts across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/count_bounds_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_count_bounds_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-count-bounds-receipt@1"
    assert all(receipt["checks"].values())
    expected = {"all": 5, "range": 2, "prefix": 1, "filtered": 2, "combined": 2}
    assert receipt["expected"] == expected
    assert receipt["python"] == expected
    assert receipt["node"] == expected
    assert receipt["import"] == expected


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_count_bounds_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.count_bounds_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "expected", "python", "node", "import"):
        assert actual[field] == expected[field], field
