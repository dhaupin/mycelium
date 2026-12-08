"""Tests for data-only lane submission validation."""

import copy
import json
from pathlib import Path

from experiments.lane_submit import load_scores, validate_submission

ROOT = Path(__file__).resolve().parent.parent


def _fixtures():
    report = json.loads((ROOT / "labs/data/lane_sweep_report.json").read_text())
    submission = json.loads(
        (ROOT / "labs/data/lane_submission_example.json").read_text()
    )
    return report, submission


def test_reference_submission_is_reproduced():
    report, submission = _fixtures()
    receipt = validate_submission(submission, report, load_scores())
    assert receipt["valid"] is True
    assert receipt["status"] == "reproduced"
    assert receipt["checks"]["known_score"] is True
    assert receipt["errors"] == []


def test_tampered_metrics_are_measured_not_reproduced():
    report, submission = _fixtures()
    changed = copy.deepcopy(submission)
    changed["metrics"]["mse"] *= 2
    receipt = validate_submission(changed, report, load_scores())
    assert receipt["valid"] is True
    assert receipt["status"] == "measured"
    assert receipt["checks"]["reproduced_metrics"] is False


def test_bad_spec_and_non_finite_metrics_are_invalid():
    report, submission = _fixtures()
    bad_spec = copy.deepcopy(submission)
    bad_spec["spec_hash"] = "0" * 64
    assert validate_submission(bad_spec, report, load_scores())["valid"] is False

    bad_metric = copy.deepcopy(submission)
    bad_metric["metrics"]["mse"] = float("nan")
    receipt = validate_submission(bad_metric, report, load_scores())
    assert receipt["valid"] is False
    assert any("finite" in error for error in receipt["errors"])
