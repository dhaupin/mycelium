"""The timing-free sweep reference has a drift gate and a pinned workflow."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_timing_free_report.py"
REFERENCE = ROOT / "labs" / "data" / "lane_sweep_report_timing_free.json"
WORKFLOW = ROOT / ".github" / "workflows" / "timing-free.yml"


def _module():
    spec = importlib.util.spec_from_file_location("check_timing_free_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _report() -> dict:
    return {
        "harness_version": "1",
        "code_version": "test",
        "corpus": {"hash": "abc", "dim": 16, "samples": 16},
        "candidates": 1,
        "passed": 1,
        "failed": 0,
        "pareto_count": 1,
        "pareto": [
            {
                "lane_id": "e8.v1.d16.b8.q6.r5",
                "metrics": {
                    "bytes_per_code": 20,
                    "mse": 0.5,
                    "self_hit": 1.0,
                },
                "floor_bits": 10.0,
                "rate_floor_ratio": 16.0,
            }
        ],
        "timing_free": True,
    }


def test_compare_reports_names_changed_keys_and_lanes():
    module = _module()
    reference = _report()
    same = module.compare_reports(reference, copy.deepcopy(reference))
    assert same["match"] is True
    assert same["differing_top_level_keys"] == []
    assert same["changed_lanes"] == []

    candidate = copy.deepcopy(reference)
    candidate["pareto"][0]["metrics"]["mse"] = 0.75
    candidate["code_version"] = "other"
    drift = module.compare_reports(reference, candidate)
    assert drift["match"] is False
    assert "code_version" in drift["differing_top_level_keys"]
    assert "pareto" in drift["differing_top_level_keys"]
    assert drift["changed_lanes"] == ["e8.v1.d16.b8.q6.r5"]
    assert drift["reference_sha256"] != drift["candidate_sha256"]


def test_cli_candidate_pass_and_fail(tmp_path, capsys):
    module = _module()
    reference = tmp_path / "reference.json"
    candidate = tmp_path / "candidate.json"
    payload = _report()
    reference.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    candidate.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    assert module.main(
        ["--reference", str(reference), "--candidate", str(candidate), "--json"]
    ) == 0
    passed = json.loads(capsys.readouterr().out)
    assert passed["schema"] == "mycelium-timing-free-gate@1"
    assert passed["ok"] is True

    payload["pareto"][0]["metrics"]["mse"] = 0.75
    candidate.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    assert module.main(
        ["--reference", str(reference), "--candidate", str(candidate)]
    ) == 1
    output = capsys.readouterr().out
    assert "FAIL" in output
    assert "e8.v1.d16.b8.q6.r5" in output
    assert "regenerate with" in output


def test_committed_reference_has_no_timing_fields_and_matches_fresh_sweep():
    module = _module()
    assert REFERENCE.is_file()
    data = json.loads(REFERENCE.read_text(encoding="utf-8"))
    assert data["timing_free"] is True
    assert "generated_at" not in data
    assert "cached" not in data

    forbidden = {"fit_ms", "encode_ms", "decode_ms", "search_ms", "within_budget", "cached"}

    def scan(node):
        if isinstance(node, dict):
            for key, value in node.items():
                assert key not in forbidden, key
                scan(value)
        elif isinstance(node, list):
            for item in node:
                scan(item)

    scan(data)
    assert data["frontier"]
    assert "floor_bits" in data["frontier"][0]
    assert "rate_floor_ratio" in data["frontier"][0]
    result = module.check(REFERENCE)
    assert result["ok"] is True, result


def test_workflow_is_read_only_pinned_and_runs_the_check():
    text = WORKFLOW.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data["permissions"] == {"contents": "read"}
    triggers = data[True]
    assert "pull_request" in triggers
    assert set(triggers["push"]["branches"]) == {"main", "staging"}
    assert "secrets." not in text
    assert "persist-credentials: false" in text
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", use) for use in uses)
    assert "scripts/check_timing_free_report.py" in text
    assert "pip install" in text and ".[experiments]" in text
