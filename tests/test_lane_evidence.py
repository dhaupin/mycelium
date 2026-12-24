"""Tests for the data-only verified lane-result ledger command."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/lane_evidence.py"
SCHEMA = "mycelium-verified-lane-results@1"


def _module():
    spec = importlib.util.spec_from_file_location("lane_evidence_test_mod", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _submission() -> dict:
    return {
        "schema": "mycelium-lane-submission@1",
        "spec": {
            "spec": 1,
            "kernel": "d4",
            "dim": 64,
            "block": 4,
            "base_bits": 4,
            "residual_bits": 0,
        },
        "spec_hash": "a" * 64,
        "corpus_hash": "b" * 64,
        "corpus_profile": "fixed-64",
        "code_version": "0.4.0",
        "harness_version": "1",
        "metrics": {
            "bytes_per_code": 24,
            "mse": 0.123,
            "recall_at_10": 0.95,
            "fit_ms": 1.0,
        },
        "command": "mycelium lane bench d4.v1.d64.b4.q4 --profile fixed-64",
    }


def _fixture(tmp_path: Path, *, number: int = 501) -> tuple[Path, Path, dict]:
    submission = _submission()
    submission_bytes = (
        json.dumps(submission, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    submission_path = tmp_path / "submission.json"
    submission_path.write_bytes(submission_bytes)
    digest = hashlib.sha256(submission_bytes).hexdigest()
    predicate = {
        "schema": "mycelium-lane-attestation@1",
        "predicateType": "https://mycelium.creadev.org/attestations/lane-reproduction/v1",
        "issue": {
            "number": number,
            "title": "Lane result: d4.v1.d64.b4.q4",
            "body_sha256": "c" * 64,
            "updated_at": "2026-12-24T07:00:00Z",
        },
        "subject": {"name": "lane-submission.json", "sha256": digest},
        "lane_id": "d4.v1.d64.b4.q4",
        "spec_hash": "a" * 64,
        "corpus_profile": "fixed-64",
        "corpus_hash": "b" * 64,
        "harness_version": "1",
        "code_version": "0.4.0",
        "trusted_commit": "d" * 40,
        "runner": {"name": "unit", "os": "Linux"},
        "reproduced": True,
        "status": "reproduced",
        "mismatched_metrics": [],
        "submitted_metrics": {
            "bytes_per_code": 24,
            "mse": 0.123,
            "recall_at_10": 0.95,
            "fit_ms": 1.0,
        },
        "measured_metrics": {
            "bytes_per_code": 24,
            "mse": 0.123,
            "recall_at_10": 0.95,
        },
        "timing_fields_excluded": ["fit_ms", "encode_ms", "decode_ms", "search_ms"],
        "generated_at": "2026-12-24T07:00:00+00:00",
    }
    predicate_path = tmp_path / "predicate.json"
    predicate_path.write_text(
        json.dumps(predicate, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return predicate_path, submission_path, predicate


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )


def _record(tmp_path: Path, predicate: Path, submission: Path, **overrides: str):
    out = tmp_path / "labs.json"
    web = tmp_path / "web.json"
    values = {
        "predicate": str(predicate),
        "submission": str(submission),
        "attestation_url": "https://github.com/dhaupin/mycelium/attestations/123",
        "attestation_id": "123",
        "recorded_at": "2026-12-24T07:05:00+00:00",
        "out": str(out),
        "web_out": str(web),
    }
    values.update(overrides)
    args = ["record"]
    for key, value in values.items():
        args.extend(["--" + key.replace("_", "-"), value])
    return _run(*args), out, web


def test_record_valid_result_writes_byte_identical_data_only_ledger(tmp_path):
    predicate, submission, _data = _fixture(tmp_path)
    completed, out, web = _record(tmp_path, predicate, submission)
    assert completed.returncode == 0, completed.stderr
    assert out.read_bytes() == web.read_bytes()
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert ledger["schema"] == SCHEMA
    assert len(ledger["results"]) == 1
    entry = ledger["results"][0]
    assert entry["issue"]["number"] == 501
    assert entry["issue"]["body_sha256"] == "c" * 64
    assert entry["issue"]["updated_at"] == "2026-12-24T07:00:00Z"
    assert entry["lane_id"] == "d4.v1.d64.b4.q4"
    assert entry["reproduced"] is True
    assert entry["status"] == "reproduced"
    assert entry["trusted_commit"] == "d" * 40
    assert entry["attestation"] == {
        "url": "https://github.com/dhaupin/mycelium/attestations/123",
        "id": "123",
        "predicate_type": "https://mycelium.creadev.org/attestations/lane-reproduction/v1",
    }
    assert entry["measured_metrics"] == {
        "bytes_per_code": 24,
        "mse": 0.123,
        "recall_at_10": 0.95,
    }
    assert "fit_ms" not in entry["submitted_metrics"]
    checked = _run("check", "--ledger", str(out), "--web-out", str(web))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert json.loads(checked.stdout)["valid"] is True


def test_record_dedupes_by_issue_and_body_hash_and_updates_new_proof(tmp_path):
    predicate, submission, _data = _fixture(tmp_path)
    first, out, web = _record(tmp_path, predicate, submission)
    assert first.returncode == 0, first.stderr
    before = out.read_bytes()

    again, _out, _web = _record(tmp_path, predicate, submission)
    assert again.returncode == 0, again.stderr
    report = json.loads(again.stdout)
    assert report["counts"] == {"added": 0, "updated": 0, "duplicates": 1}
    assert out.read_bytes() == before

    changed, _out, _web = _record(
        tmp_path,
        predicate,
        submission,
        attestation_id="124",
        attestation_url="https://github.com/dhaupin/mycelium/attestations/124",
    )
    assert changed.returncode == 0, changed.stderr
    report = json.loads(changed.stdout)
    assert report["counts"] == {"added": 0, "updated": 1, "duplicates": 0}
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert len(ledger["results"]) == 1
    assert ledger["results"][0]["attestation"]["id"] == "124"
    assert out.read_bytes() == web.read_bytes()


def test_failed_reproduction_is_recorded_with_its_mismatch(tmp_path):
    predicate_path, submission, predicate = _fixture(tmp_path)
    predicate = copy.deepcopy(predicate)
    predicate["reproduced"] = False
    predicate["status"] = "mismatch"
    predicate["mismatched_metrics"] = ["mse"]
    predicate["measured_metrics"]["mse"] = 0.5
    predicate["issued"] = "ignored"
    predicate_path.write_text(
        json.dumps(predicate, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    completed, out, web = _record(tmp_path, predicate_path, submission)
    assert completed.returncode == 0, completed.stderr
    assert out.read_bytes() == web.read_bytes()
    entry = json.loads(out.read_text(encoding="utf-8"))["results"][0]
    assert entry["reproduced"] is False
    assert entry["status"] == "not_reproduced"
    assert entry["mismatched_metrics"] == ["mse"]
    assert entry["measured_metrics"]["mse"] == 0.5


def test_record_rejects_bad_inputs_and_never_runs_command(tmp_path):
    predicate_path, submission_path, predicate = _fixture(tmp_path)
    sentinel = tmp_path / "command-ran.txt"
    payload = json.loads(submission_path.read_text(encoding="utf-8"))
    payload["command"] = f"touch {sentinel}"
    submission_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
    submission_path.write_bytes(submission_bytes)
    predicate["subject"]["sha256"] = hashlib.sha256(submission_bytes).hexdigest()
    predicate_path.write_text(json.dumps(predicate), encoding="utf-8")
    completed, _out, _web = _record(tmp_path, predicate_path, submission_path)
    assert completed.returncode == 0, completed.stderr
    assert not sentinel.exists()

    # Subject hash mismatch fails closed.
    tampered = json.loads(predicate_path.read_text(encoding="utf-8"))
    tampered["subject"]["sha256"] = "0" * 64
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")
    failed, _out, _web = _record(tmp_path, tampered_path, submission_path)
    assert failed.returncode == 2
    assert "subject.sha256" in failed.stderr

    # Issue body hash and updated_at are required from the predicate.
    missing_body = json.loads(predicate_path.read_text(encoding="utf-8"))
    del missing_body["issue"]["body_sha256"]
    missing_path = tmp_path / "missing-body.json"
    missing_path.write_text(json.dumps(missing_body), encoding="utf-8")
    failed, _out, _web = _record(tmp_path, missing_path, submission_path)
    assert failed.returncode == 2
    assert "body_sha256" in failed.stderr

    missing_time = json.loads(predicate_path.read_text(encoding="utf-8"))
    del missing_time["issue"]["updated_at"]
    missing_time_path = tmp_path / "missing-time.json"
    missing_time_path.write_text(json.dumps(missing_time), encoding="utf-8")
    failed, _out, _web = _record(tmp_path, missing_time_path, submission_path)
    assert failed.returncode == 2
    assert "updated_at" in failed.stderr

    # Only HTTPS proof URLs are accepted; no fetch happens.
    failed, _out, _web = _record(
        tmp_path,
        predicate_path,
        submission_path,
        attestation_url="http://example.test/proof",
    )
    assert failed.returncode == 2
    assert "https URL" in failed.stderr

    # Non-finite JSON is rejected.
    raw = predicate_path.read_text(encoding="utf-8").replace("0.123", "NaN", 1)
    nan_path = tmp_path / "nan.json"
    nan_path.write_text(raw, encoding="utf-8")
    failed, _out, _web = _record(tmp_path, nan_path, submission_path)
    assert failed.returncode == 2
    assert "non-finite" in failed.stderr or "invalid JSON" in failed.stderr

    # Duplicate JSON keys are rejected.
    dup_path = tmp_path / "dup.json"
    dup_path.write_text('{"schema": "x", "schema": "y"}', encoding="utf-8")
    failed, _out, _web = _record(tmp_path, dup_path, submission_path)
    assert failed.returncode == 2
    assert "duplicate" in failed.stderr


def test_check_rejects_web_drift_tampering_duplicates_and_unsafe_fields(tmp_path):
    predicate, submission, _data = _fixture(tmp_path)
    completed, out, web = _record(tmp_path, predicate, submission)
    assert completed.returncode == 0, completed.stderr
    original = json.loads(out.read_text(encoding="utf-8"))

    web.write_text(web.read_text(encoding="utf-8") + " ", encoding="utf-8")
    drift = _run("check", "--ledger", str(out), "--web-out", str(web))
    assert drift.returncode == 1
    assert any("byte-identical" in error for error in json.loads(drift.stdout)["errors"])

    bad = copy.deepcopy(original)
    bad["results"][0]["status"] = "reproduced"
    bad["results"][0]["reproduced"] = False
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    checked = _run("check", "--ledger", str(bad_path), "--web-out", str(bad_path))
    assert checked.returncode == 1
    assert any("status must match reproduced" in error for error in json.loads(checked.stdout)["errors"])

    bad = copy.deepcopy(original)
    bad["results"][0]["measured_metrics"]["command"] = "touch /tmp/never"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    checked = _run("check", "--ledger", str(bad_path), "--web-out", str(bad_path))
    assert checked.returncode == 1
    assert any("forbidden" in error for error in json.loads(checked.stdout)["errors"])

    bad = copy.deepcopy(original)
    bad["results"].append(copy.deepcopy(bad["results"][0]))
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    checked = _run("check", "--ledger", str(bad_path), "--web-out", str(bad_path))
    assert checked.returncode == 1
    assert any("duplicates" in error for error in json.loads(checked.stdout)["errors"])

    bad = copy.deepcopy(original)
    bad["results"][0]["attestation"]["url"] = "http://example.test/proof"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    checked = _run("check", "--ledger", str(bad_path), "--web-out", str(bad_path))
    assert checked.returncode == 1
    assert any("https URL" in error for error in json.loads(checked.stdout)["errors"])

    bad = copy.deepcopy(original)
    bad["results"][0]["command"] = "rm -rf /"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    checked = _run("check", "--ledger", str(bad_path), "--web-out", str(bad_path))
    assert checked.returncode == 1
    assert any("unknown fields" in error for error in json.loads(checked.stdout)["errors"])


def test_committed_ledger_is_valid_and_byte_identical():
    module = _module()
    report = module.check_ledger_files()
    assert report["valid"] is True, report["errors"]
    assert report["results"] >= 0
    assert (
        (ROOT / "labs/data/verified_lane_results.json").read_bytes()
        == (ROOT / "web/public/data/verified_lane_results.json").read_bytes()
    )


def test_script_is_data_only():
    source = SCRIPT.read_text(encoding="utf-8")
    for forbidden in (
        "subprocess",
        "os.system",
        "eval(",
        "exec(",
        "urlopen",
        "requests.",
        "socket",
        "importlib",
    ):
        assert forbidden not in source, forbidden
