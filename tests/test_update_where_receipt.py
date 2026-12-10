"""T67 receipt: bulk payload updates across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/update_where_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_update_where_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-update-where-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["updated"] == {"merged": 2, "replaced": 1}
    assert receipt["payloads"]["b"] == {
        "kind": "drop",
        "score": 2,
        "seen": True,
    }
    assert receipt["payloads"]["d"] == {"kind": "top"}
    assert receipt["wal"]["frames"] == [{"keys": ["b", "c"]}, {"keys": ["d"]}]
    assert receipt["node"]["payloads"]["d"] == {"final": True}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_update_where_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.update_where_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "updated", "payloads", "wal", "node"):
        assert actual[field] == expected[field], field
