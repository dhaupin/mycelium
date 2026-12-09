"""T58 receipt: Python and Node scan parity."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/scan_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_scan_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-scan-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["api"]["pages"][0] == [f"doc-{index:03d}" for index in range(5)]
    assert receipt["node_single"]["keys"] == receipt["api"]["filtered"]
    assert receipt["node_sharded"]["kind"] == "sharded"


@pytest.mark.skipif(
    shutil.which("python3") is None,
    reason="python is required to reproduce the receipt",
)
def test_scan_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.scan_receipt",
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
    fields = (
        "schema",
        "dim",
        "count",
        "page",
        "where",
        "api",
        "python_cli",
        "node_single",
        "node_sharded",
        "checks",
    )
    for field in fields:
        assert actual[field] == expected[field], field
