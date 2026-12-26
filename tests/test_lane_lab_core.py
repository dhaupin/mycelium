"""Tests for package-native lane profiles, verification, and the lane CLI."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mycelium import cli, lane_lab
from mycelium.lane_lab import (
    FIXED_PROFILES,
    ProfileHashMismatch,
    check_profiles,
    build_profile,
    lane_submission,
    profile_info,
    profile_names,
    run_spec,
    validate_submission_data,
    verify_submission,
)
from mycelium.store.lane_spec import LaneSpec, SearchSpec

ROOT = Path(__file__).resolve().parent.parent
DIGITS_HASH = "d86da8d18c2adca62990317dec6d75b22d4c22165129b6833c21a74b8818889a"


def test_fixed_profiles_pin_cross_language_hashes():
    expected = {
        "synthetic-64": "e2c290bab8c926e62540a9a5734882c9d851dbcf4b3d824d8e445c9852653a4a",
        "fixed-64": "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1",
        "fixed-128": "c8b8ff35ec0178218c555d1cdac79a4fbf5b6acf589ff092a4ba1692d0595cb6",
        "fixed-128-lg": "74acfcd3d9f76f0fa9e250b99260686a2ebcec70b91777c536033ad125ffa462",
        "fixed-384": "768ec92be6d2ed506946718e6e4a22f9bab6086cfd271c0a5532f03e77cc87d4",
        "fixed-768": "6767a7f2cc708485b6ee02892e4568261f6658ac953d7db9ff4ca43e269df8c1",
    }
    assert set(expected) <= set(profile_names())
    for name, digest in expected.items():
        profile = build_profile(name)
        assert profile["hash"] == digest
        info = profile_info(name)
        assert info["hash"] == digest
        json.dumps(info, allow_nan=False)
        assert profile["train"].shape == (info["train_count"], info["dim"])
        if name == "synthetic-64":
            assert profile["queries"] is None
            assert profile["self_queries"] is True
        else:
            assert profile["queries"].shape == (info["query_count"], info["dim"])
            assert profile["self_queries"] is False
            assert abs(float(profile["train"][0, 0])) > 0
    assert FIXED_PROFILES["fixed-128-lg"]["train"] == 512
    assert FIXED_PROFILES["fixed-128-lg"]["queries"] == 128
    assert FIXED_PROFILES["fixed-384"]["dim"] == 384
    assert FIXED_PROFILES["fixed-768"]["dim"] == 768


def test_legacy_metrics_match_worker_and_verifier():
    report = json.loads((ROOT / "labs/data/lane_sweep_report.json").read_text())
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    old = run_spec(lane, build_profile("synthetic-64")["train"])
    submission, receipt = lane_submission(lane, "synthetic-64")
    metrics = submission["metrics"]
    assert set(metrics) == {
        "bytes_per_code",
        "compression_ratio",
        "mse",
        "self_hit",
        "fit_ms",
        "encode_ms",
        "decode_ms",
        "search_ms",
    }
    assert metrics["bytes_per_code"] == old["bytes_per_code"]
    assert metrics["mse"] == old["mse"]
    assert metrics["self_hit"] == old["self_hit"]
    assert submission["corpus_hash"] == report["corpus"]["hash"]
    assert submission["corpus_profile"] == "synthetic-64"
    assert receipt["valid"] is True
    assert receipt["status"] == "measured"
    verified = verify_submission(submission)
    assert verified["valid"] is True
    assert verified["status"] == "reproduced"


def test_flat_and_exact_search_profiles_differ():
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    exact = LaneSpec.from_lane_id(
        "d4.v1.d64.b4.q3.search-v1-exact-c0-n0-rexact"
    )
    flat_sub, flat_receipt = lane_submission(lane, "fixed-64")
    exact_sub, exact_receipt = lane_submission(exact, "fixed-64")
    assert flat_receipt["valid"] is True
    assert exact_receipt["valid"] is True
    assert exact_sub["spec_hash"] != flat_sub["spec_hash"]
    assert exact_sub["metrics"]["query_count"] == 32
    assert flat_sub["metrics"]["query_count"] == 32
    assert exact_sub["metrics"]["recall_at_10"] == 1.0
    assert flat_sub["metrics"]["recall_at_10"] < 1.0
    assert verify_submission(flat_sub)["status"] == "reproduced"
    assert verify_submission(exact_sub)["status"] == "reproduced"

    for search in (
        SearchSpec(policy="ivf", nprobe=4),
        SearchSpec(policy="graph"),
        SearchSpec(policy="adc"),
    ):
        bad = LaneSpec("d4", 64, 4, search=search)
        with pytest.raises(ValueError, match="bench supports flat and exact"):
            lane_submission(bad, "fixed-64")
    with pytest.raises(ValueError, match="candidate_budget=0"):
        lane_submission(
            LaneSpec("d4", 64, 4, search=SearchSpec(policy="flat", candidate_budget=8)),
            "fixed-64",
        )


def test_multi_dimension_profiles():
    for name, dim in (("fixed-128", 128), ("fixed-384", 384), ("fixed-768", 768)):
        lane = LaneSpec("d4", dim, 4)
        submission, receipt = lane_submission(lane, name)
        assert receipt["valid"] is True
        metrics = submission["metrics"]
        assert metrics["query_count"] == profile_info(name)["query_count"]
        assert 0.0 <= metrics["recall_at_10"] <= 1.0
        verified = verify_submission(submission)
        assert verified["valid"] is True
        assert verified["status"] == "reproduced"


def _digits_validation_payload():
    lane = LaneSpec.from_lane_id("e8.v1.d64.b8.q6.r5")
    return {
        "schema": "mycelium-lane-submission@1",
        "submitter": "test",
        "spec": lane.to_dict(),
        "spec_hash": lane.spec_hash(),
        "corpus_hash": DIGITS_HASH,
        "corpus_profile": "digits-64",
        "code_version": "test",
        "harness_version": "1",
        "metrics": {
            "bytes_per_code": 93,
            "compression_ratio": 64 * 4 / 93,
            "mse": 0.00155731,
            "self_hit": 1.0,
            "fit_ms": 0.1,
            "encode_ms": 0.1,
            "decode_ms": 0.1,
            "search_ms": 0.1,
            "recall_at_10": 1.0,
            "query_count": 64,
        },
        "command": "browser lab export (offline)",
    }


def test_digits_metadata_validates_without_scikit_learn(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def block_sklearn(name, *args, **kwargs):
        if name == "sklearn" or name.startswith("sklearn."):
            raise ImportError("blocked sklearn for this test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_sklearn)
    info = profile_info("digits-64")
    assert info["hash"] == DIGITS_HASH
    assert info["train_count"] == 256
    assert info["query_count"] == 64
    assert info["self_queries"] is False
    json.dumps(info, allow_nan=False)

    payload = _digits_validation_payload()
    receipt = validate_submission_data(payload)
    assert receipt["valid"] is True
    assert receipt["status"] == "measured"
    assert receipt["corpus_profile"] == "digits-64"

    failed = verify_submission(payload)
    assert failed["valid"] is False
    assert any("scikit-learn" in error for error in failed["errors"])


def test_digits_real_holdout_runs_and_verifies():
    pytest.importorskip("sklearn")
    profile = build_profile("digits-64")
    assert profile["hash"] == DIGITS_HASH
    assert profile["train"].shape == (256, 64)
    assert profile["queries"].shape == (64, 64)
    assert profile["train"].dtype == profile["queries"].dtype

    flat_lane = LaneSpec.from_lane_id("e8.v1.d64.b8.q6.r5")
    flat, flat_receipt = lane_submission(flat_lane, "digits-64")
    assert flat_receipt["valid"] is True
    assert flat["corpus_hash"] == DIGITS_HASH
    assert flat["metrics"]["bytes_per_code"] == 93
    assert flat["metrics"]["mse"] == 0.00155731
    assert flat["metrics"]["recall_at_10"] == 1.0
    assert flat["metrics"]["query_count"] == 64
    flat_verify = verify_submission(flat)
    assert flat_verify["valid"] is True
    assert flat_verify["status"] == "reproduced"
    assert flat_verify["checks"]["mismatched_metrics"] == []

    exact_lane = LaneSpec.from_lane_id(
        "e8.v1.d64.b8.q7.r5.search-v1-exact-c0-n0-rexact"
    )
    exact, exact_receipt = lane_submission(exact_lane, "digits-64")
    assert exact_receipt["valid"] is True
    assert exact["metrics"]["bytes_per_code"] == 101
    assert exact["metrics"]["mse"] == 0.00042228
    assert exact["metrics"]["recall_at_10"] == 1.0
    exact_verify = verify_submission(exact)
    assert exact_verify["valid"] is True
    assert exact_verify["status"] == "reproduced"


def test_submission_validation_and_tamper_checks():
    lane = LaneSpec.from_lane_id("d4.v1.d64.b4.q3")
    submission, _ = lane_submission(lane, "fixed-64")
    tampered = copy.deepcopy(submission)
    tampered["metrics"]["mse"] *= 2.0
    assert validate_submission_data(tampered)["valid"] is True
    receipt = verify_submission(tampered)
    assert receipt["valid"] is True
    assert receipt["status"] == "measured"
    assert receipt["checks"]["reproduced_metrics"] is False
    assert "mse" in receipt["checks"]["mismatched_metrics"]

    timing_only = copy.deepcopy(submission)
    timing_only["metrics"]["fit_ms"] = 9999.0
    timing_only["metrics"]["search_ms"] = 9999.0
    assert verify_submission(timing_only)["status"] == "reproduced"

    bad_spec = copy.deepcopy(submission)
    bad_spec["spec_hash"] = "0" * 64
    bad_receipt = validate_submission_data(bad_spec)
    assert bad_receipt["valid"] is False

    bad_metric = copy.deepcopy(submission)
    bad_metric["metrics"]["mse"] = float("nan")
    bad_receipt = validate_submission_data(bad_metric)
    assert bad_receipt["valid"] is False
    assert any("finite" in error for error in bad_receipt["errors"])

    bad_bytes = copy.deepcopy(submission)
    bad_bytes["metrics"]["bytes_per_code"] = 24.9
    bad_receipt = validate_submission_data(bad_bytes)
    assert bad_receipt["valid"] is False
    assert any("bytes_per_code" in error for error in bad_receipt["errors"])

    for field, value in (
        ("code", "print('not data')"),
        ("url", "https://example.test/result"),
        ("source", "third_party"),
    ):
        unsafe = copy.deepcopy(submission)
        unsafe[field] = value
        bad_receipt = validate_submission_data(unsafe)
        assert bad_receipt["valid"] is False, field
        assert any(
            "unknown fields" in error or "forbidden" in error
            for error in bad_receipt["errors"]
        ), field

    nested = copy.deepcopy(submission)
    nested["metrics"]["url"] = "https://example.test/result"
    bad_receipt = validate_submission_data(nested)
    assert bad_receipt["valid"] is False
    assert any("forbidden data-only field" in error for error in bad_receipt["errors"])

    bad_hash = copy.deepcopy(submission)
    bad_hash["corpus_hash"] = "1" * 64
    assert validate_submission_data(bad_hash)["valid"] is False

    bad_command = copy.deepcopy(submission)
    bad_command["command"] = "rm -rf /"
    assert validate_submission_data(bad_command)["valid"] is False

    missing_recall = copy.deepcopy(submission)
    missing_recall["metrics"].pop("recall_at_10")
    assert validate_submission_data(missing_recall)["valid"] is False

    browser = copy.deepcopy(submission)
    browser["command"] = "browser lab export (offline)"
    browser["submitter"] = "browser"
    browser_receipt = validate_submission_data(browser)
    assert browser_receipt["valid"] is True
    assert verify_submission(browser)["status"] == "reproduced"


def test_cli_lane_bench_verify_and_submit(tmp_path, capsys):
    result = tmp_path / "lane-result.json"
    receipt_path = tmp_path / "lane-receipt.json"

    code = cli.main(
        [
            "lane",
            "bench",
            "e8.v1.d64.b8.q6.r5",
            "--profile",
            "fixed-64",
            "--output",
            str(result),
            "--json",
        ]
    )
    assert code == 0
    benched = json.loads(capsys.readouterr().out)
    assert benched["schema"] == "mycelium-cli@1"
    assert benched["command"] == "lane-bench"
    assert benched["ok"] is True
    assert benched["profile"] == "fixed-64"
    assert benched["submission"]["schema"] == "mycelium-lane-submission@1"
    assert benched["receipt"]["valid"] is True
    assert result.is_file()

    code = cli.main(["--json", "lane", "verify", str(result)])
    assert code == 0
    verified = json.loads(capsys.readouterr().out)
    assert verified["command"] == "lane-verify"
    assert verified["status"] == "reproduced"
    assert verified["receipt"]["valid"] is True

    code = cli.main(
        [
            "lane",
            "submit",
            str(result),
            "--receipt",
            str(receipt_path),
            "--json",
        ]
    )
    assert code == 0
    submitted = json.loads(capsys.readouterr().out)
    assert submitted["command"] == "lane-submit"
    assert submitted["valid"] is True
    assert submitted["status"] == "measured"
    assert json.loads(receipt_path.read_text())["valid"] is True

    code = cli.main(["lane", "bench", "e8.v1.d64.b8.q6.r5", "--profile", "fixed-64"])
    assert code == 0
    assert "benched e8.v1.d64.b8.q6.r5 on fixed-64" in capsys.readouterr().out

    code = cli.main(["lane", "verify", str(result)])
    assert code == 0
    assert "verified e8.v1.d64.b8.q6.r5 (reproduced)" in capsys.readouterr().out

    bad = json.loads(result.read_text())
    bad["spec_hash"] = "0" * 64
    bad_path = tmp_path / "bad-result.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    code = cli.main(["--json", "lane", "submit", str(bad_path)])
    assert code == 2
    error = json.loads(capsys.readouterr().out)
    assert error["ok"] is False
    assert error["error"]["code"] == "validation"

    code = cli.main(["lane", "bench", "not-a-lane", "--json"])
    assert code == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "validation"


def test_lane_bench_backend_option_and_public_holdout_profiles_listed():
    assert {"uci-iris-8", "uci-wine-16", "uci-cancer-32"} <= set(profile_names())
    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "lane",
            "bench",
            "d4.v1.d8.b4.q2",
            "--profile",
            "uci-iris-8",
            "--backend",
            "store",
            "--json",
        ]
    )
    assert args.profile == "uci-iris-8"
    assert args.backend == "store"


def test_cli_parses_flat_lane_commands_and_does_not_import_experiments(tmp_path):
    parser = cli.build_parser()
    assert parser.parse_args(["lane-list", str(tmp_path)]).handler is cli.cmd_lane_list
    assert parser.parse_args(["lane-show", str(tmp_path), "lane"]).handler is cli.cmd_lane_show
    script = (
        "import sys; import mycelium.cli; "
        "print('experiments' in sys.modules)"
    )
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "False"


def test_every_registered_profile_matches_its_pin():
    for name in profile_names():
        info = profile_info(name)
        try:
            built = build_profile(name)
        except RuntimeError as error:
            if "scikit-learn" in str(error):
                continue
            raise
        assert built["hash"] == info["hash"]


def test_profile_hash_guard_raises_on_drift(monkeypatch):
    monkeypatch.setitem(
        lane_lab.PROFILES,
        "fixed-64",
        dict(lane_lab.PROFILES["fixed-64"], hash="0" * 64),
    )
    with pytest.raises(ProfileHashMismatch, match="fixed-64"):
        build_profile("fixed-64")

    monkeypatch.setitem(
        lane_lab.PROFILES,
        "synthetic-64",
        dict(lane_lab.PROFILES["synthetic-64"], hash="0" * 64),
    )
    with pytest.raises(ProfileHashMismatch, match="synthetic-64"):
        build_profile("synthetic-64")


def test_check_profiles_reports_pins():
    rows = {row["name"]: row for row in check_profiles(("fixed-64", "fixed-128-lg"))}
    assert rows["fixed-64"]["ok"] is True
    assert rows["fixed-128-lg"]["ok"] is True



def test_lane_profiles_cli_lists_metadata():
    args = cli.build_parser().parse_args(["lane", "profiles"])
    result = args.handler(args)
    assert result["command"] == "lane-profiles"
    assert result["checked"] is False
    names = {row["name"] for row in result["profiles"]}
    assert {"fixed-128-lg", "synthetic-64"} <= names


def test_lane_profiles_cli_checks_pins():
    args = cli.build_parser().parse_args(["lane", "profiles", "--check"])
    result = args.handler(args)
    assert result["checked"] is True
    rows = {row["name"]: row for row in result["profiles"]}
    assert rows["fixed-64"]["ok"] is True
    assert rows["fixed-128-lg"]["ok"] is True


def test_check_profiles_skip_missing_marks_optional(monkeypatch):
    def missing(name):
        raise RuntimeError(
            "profile 'digits-64' requires scikit-learn; install .[experiments]"
        )

    monkeypatch.setattr(lane_lab, "build_profile", missing)
    rows = lane_lab.check_profiles(("digits-64",), skip_missing=True)
    assert rows[0]["ok"] is None
