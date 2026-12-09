"""T57 receipt: index-assisted search matches a full scan."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/filter_index_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_filter_index_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-filter-index-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["index_plan"]["mode"] == "index"
    assert receipt["index_plan"]["candidate_count"] == 3_333
    assert receipt["scan_plan"]["mode"] == "scan"
    assert receipt["index"]["keys"] == receipt["reference"]["keys"]


@pytest.mark.skipif(
    shutil.which("python3") is None,
    reason="python is required to reproduce the receipt",
)
def test_filter_index_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.filter_index_receipt",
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
        "k",
        "where",
        "scan_where",
        "index_plan",
        "scan_plan",
        "index",
        "reference",
        "stats",
        "checks",
    )
    for field in fields:
        assert actual[field] == expected[field], field
