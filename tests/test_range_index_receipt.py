"""T59 receipt: ordered and negative payload-index candidates."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/range_index_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_range_index_receipt_checks_are_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-range-index-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["plans"]["range"]["mode"] == "index"
    assert receipt["plans"]["range"]["candidate_count"] == 1_000
    assert receipt["plans"]["negative"]["candidate_count"] == 8_000
    assert receipt["plans"]["compound"]["candidate_count"] == 200
    assert receipt["plans"]["scan"]["mode"] == "scan"
    assert receipt["index"]["range"] == receipt["reference"]["range"]


@pytest.mark.skipif(
    shutil.which("python3") is None,
    reason="python is required to reproduce the receipt",
)
def test_range_index_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.range_index_receipt",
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
        "range",
        "negative",
        "compound",
        "plans",
        "index",
        "reference",
        "stats",
        "checks",
    )
    for field in fields:
        assert actual[field] == expected[field], field
