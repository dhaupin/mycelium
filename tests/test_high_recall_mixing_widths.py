"""Focused tests for the T277 high-recall mixing and width harness."""

from __future__ import annotations

import json
import math

import numpy as np
from scipy.spatial.distance import cdist

from experiments import high_recall_mixing_widths as hcm
from experiments.mixing_width_core import BLOCK_WIDTHS
from experiments.near_exact_holdout import compare_predictions, top_k


def test_prediction_counts_distinguish_order_from_set_and_ties():
    truth = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]])
    swapped = np.array([[1, 0, 2], [3, 4, 5], [6, 7, 8]])
    counts = compare_predictions(truth, swapped)
    assert counts["exact_order_failures"] == 1
    assert counts["exact_order_queries"] == 2
    assert counts["missed_queries"] == 0
    assert counts["zero_miss_queries"] == 3
    assert counts["missed_neighbors"] == 0

    missed = np.array([[0, 1, 9], [3, 4, 5], [6, 7, 8]])
    counts = compare_predictions(truth, missed)
    assert counts["exact_order_failures"] == 1
    assert counts["missed_queries"] == 1
    assert counts["zero_miss_queries"] == 2
    assert counts["missed_neighbors"] == 1
    assert counts["top10_hits"] == 8

    distances = np.array([[1.0, 1.0, 0.0]])
    assert top_k(distances, 3).tolist() == [[2, 0, 1]]


def test_config_matrix_and_uniform_byte_accounting():
    configs = {config["id"]: config for config in hcm.CONFIGS}
    assert len(configs) == 15
    uniform_expected = {
        "hp_scalar_b6_r8": 117,
        "hp_scalar_b6_r10": 133,
        "hp_scalar_b6_r12": 149,
        "hp_scalar_b6_r14": 165,
        "hp_scalar_b6_r16": 181,
        "hp_e8_b6_r8": 118,
        "hp_e8_b6_r10": 134,
        "hp_e8_b6_r12": 150,
        "hp_e8_b6_r14": 166,
        "hp_e8_b6_r16": 182,
    }
    for cid, expected in uniform_expected.items():
        config = configs[cid]
        assert config["kind"] == "uniform"
        codec = hcm.make_codec_for_config(config, 64)
        assert int(codec.nbytes) == expected
    block_ids = [cid for cid, c in configs.items() if c["kind"] == "block_width"]
    assert block_ids == [
        f"block_scalar_b6_avg{avg}" for avg in (10, 12, 13, 14, 15)
    ]
    for cid in block_ids:
        config = configs[cid]
        codec = hcm.make_codec_for_config(config, 64)
        assert int(codec.base_nbytes) == 49
        assert int(codec.header_nbytes) == 3
        assert int(codec.scale_bytes) == 4
        assert int(codec.target_bits) == config["target_bits"]
        assert list(BLOCK_WIDTHS) == [8, 10, 12, 14, 16]


def test_transform_specs_preserve_orthogonal_distances():
    rng = np.random.default_rng(20261220)
    train = rng.normal(size=(25, 64))
    queries = rng.normal(size=(7, 64))
    original = cdist(queries, train, metric="sqeuclidean")
    specs = hcm.build_transform_specs(fast=False)
    assert [spec["id"] for spec in specs] == [
        "identity",
        "hadamard-s1",
        "hadamard-s7",
        "hadamard-s42",
        "hadamard-s123",
    ]
    for spec in specs:
        transform = hcm.make_transform(spec, 64)
        transformed_train = transform.forward(train)
        transformed_queries = transform.forward(queries)
        assert transformed_train.shape == train.shape
        assert transformed_queries.shape == queries.shape
        roundtrip = transform.inverse(transformed_queries)
        assert np.max(np.abs(roundtrip - queries)) < 1e-10
        transformed_distances = cdist(
            transformed_queries, transformed_train, metric="sqeuclidean"
        )
        assert np.allclose(
            transformed_distances, original, rtol=1e-9, atol=1e-9
        )


def test_fast_cli_receipt_and_report_digits_only(tmp_path):
    receipt_path = tmp_path / "mixing_widths.json"
    report_path = tmp_path / "mixing_widths.md"
    exit_code = hcm.main(
        [
            "--fast",
            "--corpora",
            "digits",
            "--out",
            str(receipt_path),
            "--report",
            str(report_path),
        ]
    )
    assert exit_code == 0
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["schema"] == "mycelium-high-recall-mixing-widths@1"
    assert receipt["task_key"] == "T277-CORE-JB37J"
    assert list(receipt["corpora"]) == ["digits"]
    assert receipt["fast"] is True
    assert [item["id"] for item in receipt["transforms"]] == [
        "identity",
        "hadamard-s7",
    ]
    assert len(receipt["configs"]) == 15
    assert receipt["block_width_ladder"] == [8, 10, 12, 14, 16]
    assert len(receipt["results"]) == 3 * 15 * 2
    assert receipt["queries_per_config"] == 90

    for config in receipt["configs"]:
        if config["kind"] == "block_width":
            assert config["ladder"] == [8, 10, 12, 14, 16]
            assert config["base_nbytes"] == 49
            assert config["header_nbytes"] == 3
            assert config["scale_bytes"] == 4
        else:
            assert config["bytes_code_fixed"] in (117, 118, 133, 134, 149, 150, 165, 166, 181, 182)

    for cid, transform_rows in receipt["overall"].items():
        assert set(transform_rows) == {"identity", "hadamard-s7"}
        for tid, row in transform_rows.items():
            assert row["n_queries"] == 90
            assert row["exact_order_queries"] == 90 - row["exact_order_failures"]
            assert row["zero_miss_queries"] == 90 - row["missed_queries"]
            assert row["bytes_code_min"] <= row["bytes_code_mean"] <= row["bytes_code_max"]
            assert math.isclose(
                row["exact_order_rate"],
                row["exact_order_queries"] / 90,
                abs_tol=1e-8,
            )
            assert math.isclose(
                row["exact_set_rate"],
                row["zero_miss_queries"] / 90,
                abs_tol=1e-8,
            )
            if cid.startswith("block_scalar_"):
                assert row["bytes_code_fixed"] is False
                assert 120 <= row["bytes_code_mean"] <= 184
            else:
                assert row["bytes_code_fixed"] is True
                assert row["bytes_code_min"] == row["bytes_code_max"]

    assert receipt["overall"]["hp_scalar_b6_r16"]["identity"]["bytes_code_mean"] == 181.0
    assert receipt["overall"]["hp_e8_b6_r16"]["hadamard-s7"]["bytes_code_mean"] == 182.0

    checks = receipt["corpora"]["digits"]["transform_checks"]
    assert checks["identity"]["inverse_max_abs_error"] == 0.0
    assert checks["hadamard-s7"]["inverse_max_abs_error"] < 1e-10
    assert checks["hadamard-s7"]["n_queries"] == 90

    hadamard = receipt["findings"]["hadamard_effect"]["overall"]
    assert len(hadamard) == 10
    for cid, summary in hadamard.items():
        assert cid.startswith(("hp_scalar_", "hp_e8_"))
        assert summary["hadamard_count"] == 1
        assert "hadamard-s7" in summary["hadamard_transforms"]
        assert summary["best_transform"]["transform"] in (
            "identity",
            "hadamard-s7",
        )
        entry = summary["hadamard_transforms"]["hadamard-s7"]
        assert "exact_order_failures_delta" in entry
        assert "mse_ratio_vs_identity" in entry

    block = receipt["findings"]["block_width"]["overall"]
    assert len(block["entries"]) == 5 * 2
    assert block["uniform_scalar_r16_reference"]["bytes_code_mean"] == 181.0
    assert block["uniform_e8_r16_reference"]["bytes_code_mean"] == 182.0
    assert block["entries"][0]["bytes_code_mean"] <= block["entries"][-1]["bytes_code_mean"]
    for entry in block["entries"]:
        assert entry["target_avg_bits"] in (10, 12, 13, 14, 15)
        assert entry["bytes_code_min"] <= entry["bytes_code_mean"] <= entry["bytes_code_max"]
        assert entry["uniform_scalar_r16_bytes"] == 181.0
        assert entry["uniform_e8_r16_bytes"] == 182.0
        assert isinstance(entry["beats_uniform_r16_bytes"], bool)
    assert receipt["findings"]["per_corpus"]["digits"]["block_width"]
    assert receipt["findings"]["byte_frontier"]["shelf_exact_order"]
    block_vs_uniform = receipt["findings"]["block_width_vs_uniform_ladder"]
    assert set(block_vs_uniform) == {
        "zero_miss",
        "exact_order",
        "999_exact_order",
        "9999_exact_order",
    }
    for item in block_vs_uniform.values():
        assert set(item) == {
            "block_width_best",
            "uniform_best",
            "comparison",
        }
        assert item["comparison"] in {
            "block_lower_bytes",
            "uniform_lower_bytes",
            "tie_bytes",
            "block_missing",
            "uniform_missing",
            "both_missing",
        }

    report = report_path.read_text(encoding="utf-8")
    for expected in (
        "T277-CORE-JB37J",
        "## Question",
        "## Method",
        "## Results",
        "### Hadamard effect on uniform high-recall codecs",
        "### Block-width prototype",
        "### Byte and accuracy frontier",
        "### Per-corpus summary",
        "Block-width vs uniform ladder at matched thresholds",
        "## Findings",
        "## Caveats",
        "## Reproduce",
        "tests/test_mixing_width_core.py",
        "tests/test_high_recall_mixing_widths.py",
    ):
        assert expected in report
    for config in receipt["configs"]:
        assert f"`{config['id']}`" in report
    for entry in block["entries"]:
        assert f"`{entry['config_id']}`" in report


def test_fast_run_is_deterministic_apart_from_timings_and_timestamps(tmp_path):
    first_path = tmp_path / "first.json"
    second_path = tmp_path / "second.json"
    first = hcm.run(
        corpora=["digits"],
        fast=True,
        out=first_path,
        report=None,
    )
    second = hcm.run(
        corpora=["digits"],
        fast=True,
        out=second_path,
        report=None,
    )

    def signature(receipt):
        return {
            "schema": receipt["schema"],
            "task_key": receipt["task_key"],
            "configs": receipt["configs"],
            "transforms": receipt["transforms"],
            "overall": {
                cid: {
                    tid: {
                        key: value
                        for key, value in row.items()
                        if "ms" not in key
                    }
                    for tid, row in transform_rows.items()
                }
                for cid, transform_rows in receipt["overall"].items()
            },
            "findings": receipt["findings"],
        }

    assert json.dumps(signature(first), sort_keys=True, allow_nan=False) == json.dumps(
        signature(second), sort_keys=True, allow_nan=False
    )
    assert (tmp_path / "first.json").exists()
    assert (tmp_path / "second.json").exists()
