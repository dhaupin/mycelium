"""T55: the committed vertical-slice receipt stays complete."""

import json
from pathlib import Path

REPORT = Path(__file__).resolve().parents[1] / "labs/data/db_vslice_report.json"


def test_db_vslice_report():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    assert report["schema"] == "mycelium-db-vslice@1"
    assert report["dim"] == 64
    assert report["count"] == 128
    assert report["checks"]
    assert all(report["checks"].values())
    assert report["counts"] == {
        "database_after_delete": 127,
        "portable": 128,
        "backup": 127,
        "imported": 128,
        "restored": 127,
        "cli_imported": 128,
    }
    assert report["formats"]["portable"] == "MYCS3"
    assert report["formats"]["portable_checksum"] is True
