"""T45: the installed package is the product, not the research tree."""

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np

import mycelium

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/package_vslice_report.json"


def test_public_api_is_importable_without_research_modules():
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    assert mycelium.__version__ == version
    assert {"MyceliumDB", "MyceliumKV", "LaneSpec", "SearchSpec"}.issubset(
        set(mycelium.__all__)
    )
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import mycelium, sys; print(any(m == 'experiments' or m.startswith('scipy') for m in sys.modules))",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert proc.stdout.strip() == "False"


def test_public_api_put_search_export(tmp_path):
    from mycelium import MyceliumDB

    vectors = np.arange(32 * 64, dtype=float).reshape(32, 64) / 100.0
    db = MyceliumDB.open(tmp_path / "db.npz", dim=64, compact=True, auto_flush=False)
    db.put_many([f"k{i}" for i in range(32)], vectors)
    assert db.search(vectors[0], k=1)[0].key == "k0"
    stats = db.export_portable(tmp_path / "db.mycs")
    db.close()
    assert stats["format"] == "MYCS3"
    assert stats["file_mb"] > 0


def test_package_vslice_report_says_no_optional_imports():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    assert report["schema"] == "mycelium-package-vslice@1"
    assert report["optional_loaded"] is False
    assert report["top3_self_hit"] is True
    assert report["count"] == 512
