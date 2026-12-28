"""Scale regression gate pass/fail cases."""

import json
import re
from pathlib import Path

import pytest

from experiments.scale_contract import ContractError
from experiments.scale_gate import compare, main

ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = ROOT / ".github" / "workflows" / "scale-gate.yml"


def _receipt(**overrides):
    data = {
        "schema": "mycelium-scale-run@1",
        "code_version": "test",
        "corpus": {
            "name": "synthetic-gaussian",
            "dim": 64,
            "count": 1_000_000,
            "synthetic": True,
            "seed": 7,
        },
        "lane": "flat.exact",
        "index": "flat",
        "hardware": {"cpu": "test", "cores": 4, "ram_gb": 16},
        "runtime": {"python": "3.12"},
        "metrics": {
            "recall_at_10": 1.0,
            "qps": 1000.0,
            "p50_ms": 1.0,
            "p95_ms": 2.0,
            "p99_ms": 3.0,
            "rss_mb": 1000.0,
            "build_s": 3600.0,
            "index_bytes": 100_000_000,
            "bytes_per_query": 500.0,
        },
        "config": {"k": 10, "queries": 10},
        "failures": [],
    }
    for key, value in overrides.items():
        if key in {"metrics", "corpus"}:
            data[key].update(value)
        else:
            data[key] = value
    return data


def test_gate_passes_identical():
    result = compare(_receipt(), _receipt())
    assert result["ok"] is True
    assert result["failures"] == []


def test_gate_rejects_recall_drop():
    result = compare(_receipt(), _receipt(metrics={"recall_at_10": 0.98}))
    assert result["ok"] is False
    assert any(failure["name"] == "recall_at_10" for failure in result["failures"])


def test_gate_rejects_byte_growth():
    result = compare(
        _receipt(),
        _receipt(metrics={"index_bytes": 120_000_000, "bytes_per_query": 600.0}),
    )
    assert result["ok"] is False
    assert {failure["name"] for failure in result["failures"]} >= {
        "bytes_per_vector",
        "bytes_per_query",
    }


def test_gate_rejects_latency_growth():
    result = compare(_receipt(), _receipt(metrics={"p50_ms": 2.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "p50_ms" for failure in result["failures"])


def test_gate_rejects_qps_drop():
    result = compare(_receipt(), _receipt(metrics={"qps": 700.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "qps" for failure in result["failures"])


def test_gate_rejects_rss_growth():
    result = compare(_receipt(), _receipt(metrics={"rss_mb": 2000.0}))
    assert result["ok"] is False
    assert any(failure["name"] == "rss_mb" for failure in result["failures"])


def test_gate_skips_missing_bytes_per_query():
    result = compare(_receipt(), _receipt(metrics={"bytes_per_query": None}))
    assert result["ok"] is True
    check = next(
        check for check in result["checks"] if check["name"] == "bytes_per_query"
    )
    assert check["note"] == "skipped"


def test_gate_requires_same_corpus():
    with pytest.raises(ContractError, match="corpus.count mismatch"):
        compare(_receipt(), _receipt(corpus={"count": 2_000_000}))


def test_gate_requires_same_index():
    with pytest.raises(ContractError, match="index mismatch"):
        compare(_receipt(), _receipt(index="ivf"))


def test_scale_gate_workflow_checks_search_provenance_and_plan_pin():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "fetch-depth: 0" in text
    assert text.count("--require-same-plan") == 1
    assert text.count("--require-same-hardware") == 2
    assert 'MYCELIUM_NATIVE: "off"' in text
    assert "--pin-baseline-plan labs/data/search_perf_baseline_20k.json" in text
    assert "permissions:\n  contents: read" in text
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", text, re.MULTILINE)
    assert uses
    assert all(re.search(r"@[0-9a-f]{40}$", use) for use in uses)


def test_gate_reports_the_hardware_class_and_can_require_it():
    baseline = _receipt(hardware={"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6})
    candidate = _receipt(
        hardware={"cpu": "AMD Ryzen 7 3800X", "cores": 4, "ram_gb": 7.8}
    )
    loose = compare(baseline, candidate)
    assert loose["ok"] is True
    assert "ram_gb differs" in loose["hardware"]["mismatch"]

    with pytest.raises(ContractError, match="different hardware classes"):
        compare(baseline, candidate, require_same_hardware=True)


def test_cli_warns_about_cross_class_and_fails_when_required(tmp_path, capsys):
    baseline = _receipt(hardware={"cpu": "AMD EPYC 9B14", "cores": 4, "ram_gb": 15.6})
    candidate = _receipt(
        hardware={"cpu": "AMD Ryzen 7 3800X", "cores": 4, "ram_gb": 7.8}
    )
    baseline_path = tmp_path / "baseline.json"
    candidate_path = tmp_path / "candidate.json"
    baseline_path.write_text(json.dumps(baseline), encoding="utf-8")
    candidate_path.write_text(json.dumps(candidate), encoding="utf-8")
    argv = ["--baseline", str(baseline_path), "--candidate", str(candidate_path)]

    assert main(argv) == 0
    assert "hardware class differs" in capsys.readouterr().err

    assert main([*argv, "--require-same-hardware"]) == 2
    assert "different hardware classes" in capsys.readouterr().out
