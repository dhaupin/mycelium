"""T279 scale policy and fit precision harness tests (fast, no full run)."""

from __future__ import annotations

import json
import shutil

import numpy as np
import pytest

from experiments import high_recall_scale_fit as harness
from experiments.near_exact_holdout import _fold_from_arrays, _sha256_arrays


def _tiny_corpus(corpus_id: str, dim: int, seed: int):
    rng = np.random.default_rng(seed)
    train = rng.normal(size=(16, dim))
    queries = rng.normal(size=(4, dim))
    fold = _fold_from_arrays(corpus_id, 0, train, queries)
    return {
        "id": corpus_id,
        "description": f"tiny {corpus_id}",
        "dim": dim,
        "full_documents": 20,
        "source_meta": {"source": "test"},
        "corpus_sha256": _sha256_arrays(train, queries),
        "zero_rows_removed": 0,
        "folds": [fold],
    }


def _patch_corpora(monkeypatch):
    real = [
        _tiny_corpus("20newsgroups", 64, 1),
        _tiny_corpus("digits", 64, 2),
    ]
    sift = _tiny_corpus("sift", 128, 4)
    monkeypatch.setattr(harness, "_load_real_corpora", lambda fast: real)
    monkeypatch.setattr(
        harness, "load_sift_corpus", lambda path, fast=False: sift
    )
    return real, sift


def test_fast_run_writes_receipt_and_report(tmp_path, monkeypatch):
    _patch_corpora(monkeypatch)
    out = tmp_path / "scale_fit.json"
    report = tmp_path / "report.md"
    receipt = harness.run(
        fast=True,
        out=out,
        report=report,
        command="test-fast",
    )
    assert out.is_file() and report.is_file()
    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["schema"] == "mycelium-high-recall-scale-fit@1"
    assert loaded["task_key"] == "T279-CORE-GZXBD"
    assert loaded["fast"] is True
    assert set(loaded["by_scope"]["scale"]) == {
        harness.REAL_ROW_CORPUS,
        harness.SIFT_ROW_CORPUS,
    }
    assert set(loaded["by_scope"]["fit_precision"]) == {
        harness.REAL_ROW_CORPUS,
        harness.SIFT_ROW_CORPUS,
    }
    for scope in (harness.REAL_ROW_CORPUS, harness.SIFT_ROW_CORPUS):
        scale_configs = loaded["by_scope"]["scale"][scope]
        fit_configs = loaded["by_scope"]["fit_precision"][scope]
        assert len(scale_configs) == 2 * 3 * 4
        assert len(fit_configs) == 2 * 3 * 4
        for kernel in harness.KERNELS:
            for width in harness.WIDTHS:
                names = [
                    f"{kernel}_r{width}_{policy}"
                    for policy in harness.SCALE_POLICIES
                ]
                byte_values = {
                    scale_configs[name]["bytes_per_vector"] for name in names
                }
                assert len(byte_values) == 1
                assert all(
                    scale_configs[name]["bytes_per_vector"]
                    == fit_configs[f"{kernel}_r{width}_float64"][
                        "bytes_per_vector"
                    ]
                    for name in names
                )
                for policy in harness.SCALE_POLICIES:
                    row = scale_configs[f"{kernel}_r{width}_{policy}"]
                    assert row["total_coordinates"] > 0
                    assert 0.0 <= row["clipped_fraction"] <= 1.0
    assert set(loaded["findings"]) == {"scale", "fit_precision"}
    scale_findings = loaded["findings"]["scale"]
    assert scale_findings["by_scope"]
    assert scale_findings["summary"]
    assert scale_findings["verdict"]
    assert scale_findings["total_cases"] == 2 * 2 * 3
    assert 0 <= scale_findings["mse_lowered_cases"] <= 12
    assert 0 <= scale_findings["pareto_improved_cases"] <= 12
    assert "MSE --" not in scale_findings["verdict"]
    fit_findings = loaded["findings"]["fit_precision"]
    assert fit_findings["by_scope"]
    assert fit_findings["summary"]
    assert fit_findings["verdict"]
    assert fit_findings["baseline_precision"] == "float64"
    assert fit_findings["baseline_missed_14_16"] >= 0
    assert fit_findings["baseline_exact_order_failures_14_16"] >= 0
    for precision in ("float16", "bfloat16", "float32"):
        precision_stats = fit_findings["precision_stats_14_16"][precision]
        assert precision_stats["changed_cases_14_16"] >= 0
        assert precision_stats["preserved_cases_14_16"] >= 0
        if precision_stats["mse_ratio_min"] is not None:
            assert (
                precision_stats["mse_ratio_min"]
                <= precision_stats["mse_ratio_max"]
            )
    for scope in (harness.REAL_ROW_CORPUS, harness.SIFT_ROW_CORPUS):
        for kernel in harness.KERNELS:
            for width in harness.WIDTHS:
                entry = loaded["findings"]["fit_precision"]["by_scope"][scope][
                    f"{kernel}_r{width}"
                ]
                assert entry["baseline_precision"] == "float64"
                assert set(entry["precisions"]) == set(harness.FIT_PRECISIONS)
                assert entry["precisions"]["float64"]["preserves_baseline"]
                assert (
                    entry["least_precise_preserving_baseline"]
                    in harness.FIT_PRECISIONS
                )
    assert receipt["results"]["scale"]
    assert receipt["results"]["fit_precision"]
    assert len(loaded["results"]["scale"]) == 3 * 24
    assert len(loaded["results"]["fit_precision"]) == 3 * 24

    page = report.read_text(encoding="utf-8")
    assert page.startswith("# T279 high-recall scale choice and fit precision")
    assert "## Question" in page
    assert "## Method" in page
    assert "## Results" in page
    assert "## Findings" in page
    assert "## Caveats" in page
    assert "## Reproduce" in page
    assert "tests/test_high_recall_scale_fit.py" in page
    assert "experiment-only" in page
    assert not any(line != line.rstrip() for line in page.splitlines())

    rendered = tmp_path / "rendered.md"
    assert (
        harness.main(
            [
                "--render-only",
                "--out",
                str(out),
                "--report",
                str(rendered),
            ]
        )
        == 0
    )
    again = rendered.read_text(encoding="utf-8")
    assert "## Findings" in again
    assert "## Caveats" in again
    assert not any(line != line.rstrip() for line in again.splitlines())


def test_cli_fast_run(tmp_path, monkeypatch):
    _patch_corpora(monkeypatch)
    out = tmp_path / "cli.json"
    report = tmp_path / "cli.md"
    assert (
        harness.main(
            [
                "--fast",
                "--out",
                str(out),
                "--report",
                str(report),
            ]
        )
        == 0
    )
    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["fast"] is True
    assert loaded["task_key"] == "T279-CORE-GZXBD"
    assert report.is_file()
    assert not any(
        line != line.rstrip()
        for line in report.read_text(encoding="utf-8").splitlines()
    )


def test_fit_findings_detect_lower_precision_regression():
    scale_rows, fit_rows = harness._evaluate(
        [
            _tiny_corpus("20newsgroups", 64, 1),
            _tiny_corpus("digits", 64, 2),
            _tiny_corpus("sift", 128, 4),
        ]
    )
    scale_by_scope = harness._aggregate_scale(scale_rows)
    fit_by_scope = harness._aggregate_fit(fit_rows)
    findings = harness._build_findings(scale_by_scope, fit_by_scope)
    assert set(findings["scale"]["by_scope"]) == {
        harness.REAL_ROW_CORPUS,
        harness.SIFT_ROW_CORPUS,
    }
    for scope_findings in findings["scale"]["by_scope"].values():
        for entry in scope_findings.values():
            assert set(entry["policies"]) == set(harness.SCALE_POLICIES)
            assert entry["bytes_unchanged"] is True
            assert entry["exact_order_failure_delta"] <= 0
            assert entry["missed_query_delta"] <= 0
    for scope_findings in findings["fit_precision"]["by_scope"].values():
        for entry in scope_findings.values():
            assert entry["baseline_precision"] == "float64"
            assert entry["precisions"]["float64"][
                "missed_query_delta_vs_float64"
            ] == 0
            assert entry["precisions"]["float64"][
                "exact_order_failure_delta_vs_float64"
            ] == 0
            assert entry["precisions"]["float32"]["fit_storage_bytes"] * 2 == (
                entry["precisions"]["float64"]["fit_storage_bytes"]
            )
            assert entry["precisions"]["float16"]["fit_storage_bytes"] * 2 == (
                entry["precisions"]["float32"]["fit_storage_bytes"]
            )
