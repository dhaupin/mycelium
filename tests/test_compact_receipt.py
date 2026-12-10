"""T69 receipt: explicit compaction across Python and Node."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs/data/compact_receipt.json"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_compact_receipt_is_green():
    receipt = _load(RECEIPT)
    assert receipt["schema"] == "mycelium-compact-receipt@1"
    assert all(receipt["checks"].values())
    assert receipt["python"]["wal_bytes_before"] > 0
    assert receipt["python"]["wal_bytes_after"] == 0
    assert receipt["python"]["compacted"] is True
    assert receipt["node"]["mode"] == "full"
    assert receipt["import"] == {"count": 3, "payload": {"k": "c"}}


@pytest.mark.skipif(
    shutil.which("python3") is None or shutil.which("node") is None,
    reason="python and node are required to reproduce the receipt",
)
def test_compact_receipt_reproduces(tmp_path):
    output = tmp_path / "receipt.json"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-m", "experiments.compact_receipt", "--output", str(output)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    expected = _load(RECEIPT)
    actual = _load(output)
    for field in ("schema", "dim", "checks", "import"):
        assert actual[field] == expected[field], field
    for field in ("wal_bytes_before", "wal_bytes_after", "compacted", "count"):
        assert actual["python"][field] == expected["python"][field], field
    assert actual["node"]["mode"] == expected["node"]["mode"]
    assert actual["node"]["count"] == expected["node"]["count"]
