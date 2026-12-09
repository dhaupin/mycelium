"""T42a: the Node 7+5 lane gate."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/data/lane_node_conformance.json"


def test_node_reads_101_byte_7_plus_5_lane():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    assert report["lane"] == "e8.v1.d64.b8.q7.r5"
    assert report["code_nbytes"] == 101
    assert report["node"]["code_nbytes"] == 101
    assert report["node"]["codec"] == "packed-residual-e8"
    assert report["node"]["count"] == 256
    assert report["node_top_matches"] is True
    assert report["node_reads_7_5"] is True
