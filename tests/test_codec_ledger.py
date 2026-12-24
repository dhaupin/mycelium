"""Tests for the maintainer verified-candidate ledger command."""

from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from mycelium.lane_lab import lane_submission
from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/codec_ledger.py"
SCHEMA = "mycelium-codec-candidates@1"


def _load_ledger_module():
    spec = importlib.util.spec_from_file_location("codec_ledger_test_mod", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _run(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        check=check,
    )


def _submission(tmp_path: Path, lane_id: str, profile: str, name: str) -> Path:
    lane = LaneSpec.from_lane_id(lane_id)
    submission, receipt = lane_submission(lane, profile)
    assert receipt["valid"] is True
    assert receipt["status"] == "measured"
    path = tmp_path / name
    path.write_text(json.dumps(submission, indent=2) + "\n", encoding="utf-8")
    return path


def test_build_verifies_reproduces_and_checks_web_copy(tmp_path):
    flat = _submission(tmp_path, "d4.v1.d64.b4.q3", "fixed-64", "flat.json")
    exact = _submission(
        tmp_path,
        "d4.v1.d64.b4.q3.search-v1-exact-c0-n0-rexact",
        "fixed-64",
        "exact.json",
    )
    out = tmp_path / "labs.json"
    web = tmp_path / "web.json"

    result = _run("build", str(flat), str(exact), "--out", str(out), "--web-out", str(web))
    assert result.returncode == 0, result.stderr
    assert out.read_bytes() == web.read_bytes()
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert ledger["schema"] == SCHEMA
    assert ledger["summary"] == {
        "accepted": 2,
        "rejected": 0,
        "duplicates": 0,
        "input_files": 2,
    }
    assert len(ledger["rows"]) == 2
    for row in ledger["rows"]:
        assert row["verified_status"] == "reproduced"
        assert row["promotion_status"] == "not-promoted"
        assert row["corpus_profile"] == "fixed-64"
        assert row["bench_backend"] == "compute"
        assert row["metrics"]["bytes_per_code"] == 24
        assert row["sources"] and not row["sources"][0].startswith("/")
    # The exact-search row has the same bytes and MSE as flat but higher recall,
    # so it dominates flat in the fixed-64 compute frontier.
    assert len(ledger["pareto"]) == 1
    assert ledger["pareto"][0]["lane_id"] == (
        "d4.v1.d64.b4.q3.search-v1-exact-c0-n0-rexact"
    )
    assert ledger["pareto"][0]["recall_at_10"] == 1.0

    checked = _run("check", "--ledger", str(out), "--web-out", str(web))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert json.loads(checked.stdout)["valid"] is True

    # Rebuilding with the inputs in another order is byte-stable.
    out2 = tmp_path / "labs2.json"
    web2 = tmp_path / "web2.json"
    second = _run(
        "build",
        "--submissions",
        str(exact),
        "--submissions",
        str(flat),
        "--out",
        str(out2),
        "--web-out",
        str(web2),
    )
    assert second.returncode == 0, second.stderr
    assert out2.read_bytes() == out.read_bytes()


def test_tampered_invalid_nonfinite_oversize_are_rejected(tmp_path):
    valid = _submission(tmp_path, "d4.v1.d64.b4.q3", "fixed-64", "valid.json")
    tampered = json.loads(valid.read_text(encoding="utf-8"))
    tampered["metrics"]["mse"] *= 2.0
    tampered_path = tmp_path / "tampered.json"
    tampered_path.write_text(json.dumps(tampered), encoding="utf-8")

    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not json", encoding="utf-8")
    nonfinite = tmp_path / "nonfinite.json"
    nonfinite.write_text('{"schema": NaN}', encoding="utf-8")
    not_object = tmp_path / "array.json"
    not_object.write_text("[1, 2, 3]", encoding="utf-8")
    oversized = tmp_path / "oversized.json"
    oversized.write_text(" " * (256 * 1024 + 10), encoding="utf-8")

    inputs = tmp_path / "inputs"
    inputs.mkdir()
    for path in (tampered_path, malformed, nonfinite, not_object, oversized):
        path.rename(inputs / path.name)
    out = tmp_path / "out.json"
    web = tmp_path / "web.json"
    result = _run(
        "build",
        str(inputs),
        "--out",
        str(out),
        "--web-out",
        str(web),
        "--strict",
    )
    assert result.returncode == 1
    assert out.exists()
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert ledger["rows"] == []
    assert ledger["pareto"] == []
    assert ledger["summary"]["accepted"] == 0
    assert ledger["summary"]["rejected"] == 5
    assert ledger["summary"]["input_files"] == 5
    checker = _run("check", "--ledger", str(out), "--web-out", str(web))
    assert checker.returncode == 0, checker.stdout + checker.stderr


def test_duplicate_submissions_are_deduplicated(tmp_path):
    source = _submission(tmp_path, "d4.v1.d64.b4.q3", "fixed-64", "source.json")
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "a.json").write_bytes(source.read_bytes())
    (inputs / "b.json").write_bytes(source.read_bytes())
    out = tmp_path / "out.json"
    web = tmp_path / "web.json"
    result = _run("build", str(inputs), "--out", str(out), "--web-out", str(web))
    assert result.returncode == 0, result.stderr
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert ledger["summary"]["accepted"] == 1
    assert ledger["summary"]["duplicates"] == 1
    assert ledger["summary"]["input_files"] == 2
    assert ledger["rows"][0]["sources"] == ["a.json", "b.json"]


def test_submitted_command_is_never_executed(tmp_path):
    source = _submission(tmp_path, "d4.v1.d64.b4.q3", "fixed-64", "source.json")
    marker = tmp_path / "command-was-executed"
    data = json.loads(source.read_text(encoding="utf-8"))
    data["command"] = (
        "mycelium lane bench d4.v1.d64.b4.q3 --profile fixed-64; "
        f"touch {marker}"
    )
    assert len(data["command"]) < 300
    source.write_text(json.dumps(data), encoding="utf-8")
    out = tmp_path / "out.json"
    result = _run("build", str(source), "--out", str(out), "--web-out", str(tmp_path / "web.json"))
    assert result.returncode == 0, result.stderr
    ledger = json.loads(out.read_text(encoding="utf-8"))
    assert ledger["summary"]["accepted"] == 1
    assert not marker.exists()


def test_pareto_dominance_and_ties():
    module = _load_ledger_module()
    def row(lane_id, profile, backend, spec, bytes_code, mse, recall):
        return {
            "lane_id": lane_id,
            "spec_hash": spec,
            "corpus_profile": profile,
            "corpus_kind": "real",
            "bench_backend": backend,
            "search_profile": "flat.v1.c0.n0.rnone",
            "metrics": {
                "bytes_per_code": bytes_code,
                "mse": mse,
                "recall_at_10": recall,
                "self_hit": 0.0,
                "query_count": 10,
            },
        }

    rows = [
        row("dominated", "p", "compute", "a", 10, 1.0, 0.9),
        row("frontier-low-mse", "p", "compute", "b", 10, 0.5, 0.9),
        row("frontier-tie", "p", "compute", "d", 10, 0.5, 0.9),
        row("frontier-low-bytes", "p", "compute", "c", 8, 1.0, 0.8),
        row("other-backend", "p", "store", "e", 20, 2.0, 0.1),
        row("other-profile", "q", "compute", "f", 10, 1.0, 0.9),
    ]
    pareto = module.compute_pareto(rows)
    ids = [entry["lane_id"] for entry in pareto]
    assert "dominated" not in ids
    assert "frontier-low-mse" in ids
    assert "frontier-tie" in ids
    assert "frontier-low-bytes" in ids
    assert "other-backend" in ids
    assert "other-profile" in ids
    assert len(pareto) == 5


def test_check_rejects_tampered_ledger_and_web_drift(tmp_path):
    source = _submission(tmp_path, "d4.v1.d64.b4.q3", "fixed-64", "source.json")
    out = tmp_path / "out.json"
    web = tmp_path / "web.json"
    assert _run("build", str(source), "--out", str(out), "--web-out", str(web)).returncode == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    bad = copy.deepcopy(payload)
    bad["rows"][0]["promotion_status"] = "default"
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad), encoding="utf-8")
    result = _run("check", "--ledger", str(bad_path), "--web-out", str(web))
    assert result.returncode == 1
    assert any("promotion_status" in error for error in json.loads(result.stdout)["errors"])

    web.write_text(web.read_text(encoding="utf-8") + " ", encoding="utf-8")
    drift = _run("check", "--ledger", str(out), "--web-out", str(web))
    assert drift.returncode == 1
    errors = json.loads(drift.stdout)["errors"]
    assert any("byte-identical" in error for error in errors)
