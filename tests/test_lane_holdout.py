"""Tests for the committed public holdout pack and multi-split rigor."""

from __future__ import annotations

import builtins
import copy
import hashlib
import json
import math
import sys
import types

import pytest

from mycelium import cli
from mycelium.lane_lab import (
    HOLDOUT_DIR,
    HOLDOUT_SPECS,
    build_profile,
    evaluate_lane,
    lane_submission,
    profile_info,
    profile_names,
    validate_submission_data,
    verify_submission,
)
from mycelium.store.lane_spec import LaneSpec, SearchSpec


def test_public_holdout_fixtures_are_committed_public_data():
    assert set(HOLDOUT_SPECS) <= set(profile_names())
    manifest = json.loads((HOLDOUT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "mycelium-public-holdout-manifest@1"
    assert {entry["profile"] for entry in manifest["profiles"]} == set(HOLDOUT_SPECS)
    attribution = " ".join(
        (HOLDOUT_DIR / "ATTRIBUTION.md").read_text(encoding="utf-8").split()
    )
    for name, spec in HOLDOUT_SPECS.items():
        path = HOLDOUT_DIR / spec["fixture_file"]
        assert path.is_file()
        assert hashlib.sha256(path.read_bytes()).hexdigest() == spec["fixture_sha256"]
        payload = json.loads(path.read_text(encoding="utf-8"))
        assert payload["schema"] == "mycelium-public-holdout@1"
        assert payload["kind"] == "real-public-holdout"
        assert payload["license"] == "CC BY 4.0"
        assert payload["doi"] == spec["doi"]
        assert " ".join(spec["citation"].split()) in attribution
        assert spec["source_url"] in payload["dataset_url"]
        rows = payload["rows"]
        assert len(rows) >= spec["train"] + spec["queries"]
        assert all(len(row) == spec["dim"] for row in rows)
        assert all(math.isfinite(value) for row in rows for value in row)
        info = profile_info(name)
        assert info["hash"] == spec["hash"]
        assert info["kind"] == "real-public-holdout"
        assert info["self_queries"] is False
        assert info["split_count"] == 3
        assert len(info["splits"]) == 3
        assert [split["hash"] for split in info["splits"]] == [
            split["hash"] for split in spec["splits"]
        ]
        json.dumps(info, allow_nan=False)


def test_public_holdouts_load_without_scikit_learn(monkeypatch):
    real_import = builtins.__import__

    def block_sklearn(name, *args, **kwargs):
        if name == "sklearn" or name.startswith("sklearn."):
            raise ImportError("blocked sklearn for this test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_sklearn)
    for name in HOLDOUT_SPECS:
        info = profile_info(name)
        profile = build_profile(name)
        assert profile["hash"] == info["hash"]
        assert len(profile["splits"]) == 3
        assert profile["train"].shape == (info["train_count"], info["dim"])
        assert profile["queries"].shape == (info["query_count"], info["dim"])
        assert profile["self_queries"] is False
        assert profile["train"].dtype == profile["queries"].dtype
        for split, split_info in zip(profile["splits"], info["splits"]):
            assert split["hash"] == split_info["hash"]
            assert split["train"].shape == (info["train_count"], info["dim"])
            assert split["queries"].shape == (info["query_count"], info["dim"])


def _ci95(values):
    count = len(values)
    mean = sum(values) / count
    variance = sum((value - mean) ** 2 for value in values) / (count - 1)
    std = math.sqrt(variance)
    margin = 4.302652729911275 * std / math.sqrt(count)
    return mean, std, max(0.0, mean - margin), mean + margin


def test_public_holdout_runs_three_splits_with_spread_and_counters():
    name = "uci-iris-8"
    lane = LaneSpec("d4", 8, 4)
    submission, receipt = lane_submission(lane, name)
    assert receipt["valid"] is True
    assert submission["corpus_profile"] == name
    assert submission["corpus_hash"] == HOLDOUT_SPECS[name]["hash"]
    metrics = submission["metrics"]
    assert metrics["split_count"] == 3
    assert metrics["query_count"] == 150
    assert metrics["bytes_per_code"] == 4
    assert metrics["candidates_scanned"] == 3 * 50 * 100
    assert metrics["bytes_read"] == 3 * 50 * 100 * 4
    for field in ("mse", "self_hit", "recall_at_10"):
        assert 0.0 <= metrics[f"{field}_std"]
        assert 0.0 <= metrics[f"{field}_ci95_low"] <= metrics[field]
        assert metrics[field] <= metrics[f"{field}_ci95_high"] <= 1.0

    # Cross-check the confidence interval against a direct calculation from
    # the three frozen split values.
    profile = build_profile(name)
    split_metrics = [
        evaluate_lane(lane, {**split, "queries": split["queries"]})
        for split in profile["splits"]
    ]
    mean, std, low, high = _ci95([row["mse"] for row in split_metrics])
    assert metrics["mse"] == pytest.approx(mean, abs=1e-8)
    assert metrics["mse_std"] == pytest.approx(std, abs=1e-8)
    assert metrics["mse_ci95_low"] == pytest.approx(low, abs=1e-8)
    assert metrics["mse_ci95_high"] == pytest.approx(high, abs=1e-8)
    assert metrics["query_count"] == sum(row["query_count"] for row in split_metrics)

    verified = verify_submission(submission)
    assert verified["valid"] is True
    assert verified["status"] == "reproduced"
    assert verified["checks"]["mismatched_metrics"] == []

    for field, value in (
        ("candidates_scanned", metrics["candidates_scanned"] + 1),
        ("bytes_read", metrics["bytes_read"] + 1),
        ("split_count", 2),
        ("mse_std", metrics["mse_std"] + 0.5),
        ("recall_at_10_ci95_high", 0.01),
        ("self_hit_std", metrics["self_hit_std"] + 0.5),
    ):
        tampered = copy.deepcopy(submission)
        tampered["metrics"][field] = value
        check = verify_submission(tampered)
        assert check["valid"] is True, field
        assert check["status"] == "measured", field
        assert field in check["checks"]["mismatched_metrics"], field


def test_public_holdout_exact_counters_and_dimensions():
    for name, spec in HOLDOUT_SPECS.items():
        lane = LaneSpec("d4", spec["dim"], 4)
        profile = build_profile(name)
        submission, receipt = lane_submission(lane, name)
        assert receipt["valid"] is True
        assert submission["metrics"]["bytes_per_code"] == spec["dim"] * 4 // 8
        assert submission["metrics"]["query_count"] == 3 * spec["queries"]
        assert submission["metrics"]["candidates_scanned"] == (
            3 * spec["queries"] * spec["train"]
        )
        assert submission["metrics"]["bytes_read"] == (
            submission["metrics"]["candidates_scanned"]
            * submission["metrics"]["bytes_per_code"]
        )
        assert verify_submission(submission)["status"] == "reproduced"
        assert len(profile["splits"]) == 3

        exact = LaneSpec(
            "d4",
            spec["dim"],
            4,
            search=SearchSpec(policy="exact", rerank="exact"),
        )
        exact_sub, exact_receipt = lane_submission(exact, name)
        assert exact_receipt["valid"] is True
        assert exact_sub["metrics"]["recall_at_10"] == 1.0
        assert exact_sub["metrics"]["candidates_scanned"] == (
            3 * spec["queries"] * spec["train"]
        )
        assert exact_sub["metrics"]["bytes_read"] == (
            exact_sub["metrics"]["candidates_scanned"] * spec["dim"] * 4
        )
        assert verify_submission(exact_sub)["status"] == "reproduced"


def test_holdout_profiles_reject_bad_dim_and_cli_lists_them(capsys):
    with pytest.raises(ValueError, match="does not match corpus dim"):
        lane_submission(LaneSpec("d4", 64, 4), "uci-iris-8")

    parser = cli.build_parser()
    parsed = parser.parse_args(
        ["lane", "bench", "d4.v1.d8.b4.q2", "--profile", "uci-iris-8", "--json"]
    )
    assert parsed.profile == "uci-iris-8"
    assert parsed.backend == "compute"
    code = cli.main(
        ["--json", "lane", "bench", "d4.v1.d8.b4.q2", "--profile", "uci-iris-8"]
    )
    assert code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["profile"] == "uci-iris-8"
    assert output["submission"]["metrics"]["split_count"] == 3
    assert output["receipt"]["valid"] is True


def test_store_backend_hook_and_validation_with_fake_store(monkeypatch):
    calls = []

    def evaluate_store_lane(spec, profile):
        calls.append((spec.lane_id(), profile["hash"]))
        return {
            "bytes_per_code": 4,
            "compression_ratio": 8.0,
            "mse": 0.1,
            "self_hit": 1.0,
            "recall_at_10": 0.9,
            "query_count": 50,
            "candidates_scanned": 5000,
            "bytes_read": 20000,
            "fit_ms": 0.01,
            "encode_ms": 0.01,
            "decode_ms": 0.01,
            "search_ms": 0.01,
        }

    fake = types.ModuleType("mycelium.lane_store")
    fake.evaluate_store_lane = evaluate_store_lane
    monkeypatch.setitem(sys.modules, "mycelium.lane_store", fake)

    lane = LaneSpec("d4", 8, 4)
    submission, receipt = lane_submission(lane, "uci-iris-8", backend="store")
    assert receipt["valid"] is True
    assert submission["bench_backend"] == "store"
    assert " --backend store" in submission["command"]
    assert len(calls) == 3
    verified = verify_submission(submission)
    assert verified["valid"] is True
    assert verified["status"] == "reproduced"
    assert len(calls) == 6

    ivf = LaneSpec(
        "d4",
        8,
        4,
        search=SearchSpec(
            policy="ivf", candidate_budget=64, nprobe=4, rerank="exact"
        ),
    )
    ivf_submission, ivf_receipt = lane_submission(ivf, "uci-iris-8", backend="store")
    assert ivf_receipt["valid"] is True
    assert ivf_submission["spec"]["search"]["policy"] == "ivf"

    bad = copy.deepcopy(submission)
    bad["bench_backend"] = "remote"
    assert validate_submission_data(bad)["valid"] is False

    compute_bad = LaneSpec(
        "d4", 64, 4, search=SearchSpec(policy="ivf", nprobe=4)
    )
    with pytest.raises(ValueError, match="bench supports flat and exact"):
        lane_submission(compute_bad, "fixed-64")

    store_bad = LaneSpec(
        "d4",
        64,
        4,
        search=SearchSpec(policy="adc", candidate_budget=8, nprobe=2),
    )
    with pytest.raises(ValueError, match="store bench supports flat, exact, ivf, and graph"):
        lane_submission(store_bad, "fixed-64", backend="store")


def test_store_backend_real_module_flat_holdout_when_available():
    pytest.importorskip("mycelium.lane_store")
    lane = LaneSpec("d4", 8, 4)
    submission, receipt = lane_submission(lane, "uci-iris-8", backend="store")
    assert receipt["valid"] is True
    assert submission["bench_backend"] == "store"
    assert submission["metrics"]["split_count"] == 3
    assert submission["metrics"]["candidates_scanned"] > 0
    assert submission["metrics"]["bytes_read"] > 0
    verified = verify_submission(submission)
    assert verified["valid"] is True
    assert verified["status"] == "reproduced"
