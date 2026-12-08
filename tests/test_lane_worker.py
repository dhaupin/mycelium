"""Tests for the fixed-corpus community worker."""

import json
from pathlib import Path

import pytest

from experiments.lane_worker import build_submission
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent


def test_worker_submission_reproduces_a_known_lane():
    report = json.loads((ROOT / "labs/data/lane_sweep_report.json").read_text())
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q2")
    submission, receipt = build_submission(lane, report)
    assert submission["spec_hash"] == lane.spec_hash()
    assert submission["corpus_hash"] == report["corpus"]["hash"]
    assert receipt["valid"] is True
    assert receipt["status"] == "reproduced"
    assert submission["command"].startswith("python -m experiments.lane_worker")


def test_worker_rejects_a_dimension_mismatch():
    report = json.loads((ROOT / "labs/data/lane_sweep_report.json").read_text())
    with pytest.raises(ValueError, match="does not match corpus dim"):
        build_submission(LaneSpec.from_lane_id("e8.v1.d128.b8.q6.r5"), report)
