"""T66 receipt: filtered counts and filtered deletion across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/count_delete_where_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_count_delete_where_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-count-delete-where-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["counts"] == {"total": 4, "dropped": 2, "high": 2}
    assert receipt["deleted"] == 2
    assert receipt["payloads"] == {
        "a": {"kind": "keep", "score": 1},
        "d": {"kind": "keep", "score": 4},
    }
    assert receipt["wal"] == {"op": "delete_many", "keys": ["b", "c"]}
    assert receipt["node"]["payload"] == {"kind": "keep", "score": 4}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_count_delete_where_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "experiments.count_delete_where_receipt",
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
    for field in ("schema", "dim", "checks", "counts", "deleted", "payloads", "wal", "node"):
        assert actual[field] == expected[field], field
