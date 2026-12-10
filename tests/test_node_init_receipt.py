"""T68 receipt: Node-created snapshots are readable by Python."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/node_init_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_node_init_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-node-init-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["created"] == {"count": 4, "codec": "packed-residual-e8"}
    assert receipt["search"] == ["a", "b"]
    assert receipt["python"]["seeded_keys"] == ["a", "b"]
    assert receipt["python"]["empty_payload"] == {"source": "node"}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_node_init_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.node_init_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "created", "search", "python"):
        assert actual[field] == expected[field], field
