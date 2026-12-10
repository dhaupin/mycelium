"""T62 receipt: partial updates and payload merges."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/update_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_update_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-update-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["payloads"]["a"] == {
        "keep": 1,
        "nested": {"b": 2},
        "new": 3,
    }
    assert receipt["payloads"]["b"] == {"x": 1}
    assert receipt["count"] == 3
    assert receipt["node"]["payloads"]["b"] == {"node": 2}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_update_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.update_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    fields = ("schema", "dim", "checks", "payloads", "count", "node")
    for field in fields:
        assert actual[field] == expected[field], field
