"""Agent-facing ergonomics: constructors, schema errors, doctor, golden guard."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _module(relative: str, name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_lane_spec_constructors_match_lane_ids():
    from mycelium.store.lane_spec import LaneSpec

    assert LaneSpec.d4(128, 8).lane_id() == "d4.v1.d128.b4.q8"
    assert LaneSpec.e8(128, 6, 5).lane_id() == "e8.v1.d128.b8.q6.r5"
    assert LaneSpec.d4(64, 4).dim == 64
    assert LaneSpec.e8(384, 5, 6).residual_bits == 6


def test_submission_error_lists_allowed_fields():
    from mycelium.lane_lab import _data_only_errors, submission_schema

    errors = _data_only_errors({"schema": "x", "bogus": 1})
    joined = " ".join(errors)
    assert "bogus" in joined
    assert "allowed:" in joined
    assert "spec" in joined
    schema = submission_schema()
    assert schema["schema"]
    assert "spec" in schema["allowed_fields"]


def test_lane_submit_prints_schema(capsys):
    submit = _module("experiments/lane_submit.py", "lane_submit")
    submit.main(["--print-schema"])
    printed = json.loads(capsys.readouterr().out)
    assert printed["schema"]
    assert "spec" in printed["allowed_fields"]


def test_doctor_reports_profiles():
    doctor = _module("experiments/doctor.py", "doctor")
    report = doctor.collect()
    assert report["python"]
    assert report["imports"]["numpy"]["ok"] is True
    assert "fixed-128" in report["profiles"]


def test_codec_golden_refuses_to_overwrite_without_force():
    golden = _module("experiments/codec_golden.py", "codec_golden")
    assert golden.main([]) == 1
