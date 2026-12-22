"""Live docs frame generator and committed frame contract."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "live_frame.py"
COMMITTED = ROOT / "web" / "public" / "data" / "live-frame.json"
DEFAULT_RECEIPT = ROOT / "labs" / "data" / "lane_default.json"
REAL_REPORT = ROOT / "labs" / "data" / "lane_real_report.json"


def _module():
    spec = importlib.util.spec_from_file_location("live_frame", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _temp_tree(tmp_path, monkeypatch):
    module = _module()
    data = tmp_path / "labs" / "data"
    data.mkdir(parents=True)
    shutil.copy2(DEFAULT_RECEIPT, data / "lane_default.json")
    shutil.copy2(REAL_REPORT, data / "lane_real_report.json")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "OUTPUT", tmp_path / "web" / "public" / "data" / "live-frame.json")
    return module, tmp_path


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_committed_lanes_frame_matches_receipts():
    module = _module()
    assert module.main(["--check", "--quiet"]) == 0

    frame = _load_json(COMMITTED)
    module.validate_payload(frame)
    assert frame["schema"] == "mycelium-live-frame@1"
    assert frame["generated_from"] == [
        "labs/data/lane_default.json",
        "labs/data/lane_real_report.json",
    ]

    default = _load_json(DEFAULT_RECEIPT)
    report = _load_json(REAL_REPORT)
    lanes = frame["frames"]["lanes"]
    assert lanes["title"] == "Lane frontier"
    assert lanes["columns"] == ["lane", "status", "bytes", "recall@10"]
    assert lanes["scope"] == "20newsgroups-lsa holdout, 64D"
    assert lanes["rows"]

    stable = [row for row in lanes["rows"] if row["status"] == "stable"]
    assert len(stable) == 1
    stable_row = stable[0]
    assert stable_row["lane_id"] == default["example_lane_id"]
    assert stable_row["cells"][0] == "packed-residual-e8 6+5"
    assert stable_row["cells"][1] == "stable"

    report_rows = {row["lane_id"]: row for row in report["pareto"]}
    assert {row["lane_id"] for row in lanes["rows"]} == set(report_rows)
    assert {row["status"] for row in lanes["rows"]} == {"stable", "frontier"}
    assert len(lanes["rows"]) == report["pareto_count"] == 22

    default_metrics = report_rows[default["example_lane_id"]]["metrics"]
    assert stable_row["cells"][2] == f"{default_metrics['bytes_per_code']:g} B"
    assert stable_row["cells"][3] == f"{default_metrics['recall_at_10'] * 100:.1f}%"

    for row in lanes["rows"]:
        assert row["source"] == "labs/data/lane_real_report.json"
        assert row["scope"] == lanes["scope"]
        assert row["status"] in module.ALLOWED_STATUSES
        if row["status"] == "frontier":
            metrics = report_rows[row["lane_id"]]["metrics"]
            assert row["cells"] == [
                row["lane_id"],
                "frontier",
                f"{metrics['bytes_per_code']:g} B",
                f"{metrics['recall_at_10'] * 100:.1f}%",
            ]

    sources = {source["label"]: source for source in lanes["sources"]}
    assert sources["default"]["path"] == "labs/data/lane_default.json"
    assert sources["default"]["sha256"] == _sha256(DEFAULT_RECEIPT)
    assert sources["receipt"]["path"] == "labs/data/lane_real_report.json"
    assert sources["receipt"]["sha256"] == _sha256(REAL_REPORT)


def test_build_is_deterministic_and_stable_is_first():
    module = _module()
    first = module.build_payload()
    second = module.build_payload()
    assert first == second
    assert module.serialize(first) == module.serialize(second)
    rows = first["frames"]["lanes"]["rows"]
    assert rows[0]["status"] == "stable"
    rest_bytes = []
    for row in rows[1:]:
        assert row["status"] == "frontier"
        rest_bytes.append((float(row["cells"][2].split()[0]), row["lane_id"]))
    assert rest_bytes == sorted(rest_bytes)


def test_build_writes_and_check_detects_stale_output(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    assert module.main(["--quiet"]) == 0
    output = module.OUTPUT
    assert output.is_file()
    assert module.main(["--check", "--quiet"]) == 0

    # A receipt edit must require a regenerated frame, even when only the
    # receipt bytes changed (the source digest is part of the frame).
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report_path.write_text(report_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    assert module.main(["--check", "--quiet"]) == 1

    assert module.main(["--quiet"]) == 0
    assert module.main(["--check", "--quiet"]) == 0
    output.unlink()
    assert module.main(["--check", "--quiet"]) == 1


def test_check_rejects_unknown_status_in_existing_frame(tmp_path, monkeypatch):
    module, _ = _temp_tree(tmp_path, monkeypatch)
    assert module.main(["--quiet"]) == 0
    output = module.OUTPUT
    frame = _load_json(output)
    frame["frames"]["lanes"]["rows"][0]["status"] = "experimental"
    output.write_text(json.dumps(frame), encoding="utf-8")

    with pytest.raises(module.FrameError, match="unknown frame status"):
        module.validate_payload(frame)
    assert module.main(["--check", "--quiet"]) == 1


def _set_unknown_receipt_status(report):
    report["pareto"][0]["status"] = "error"


def _remove_pareto(report):
    del report["pareto"]


def _break_pareto_count(report):
    report["pareto_count"] += 1


def _remove_default_lane(report):
    default = json.loads(DEFAULT_RECEIPT.read_text(encoding="utf-8"))
    report["pareto"] = [
        row for row in report["pareto"] if row["lane_id"] != default["example_lane_id"]
    ]
    report["pareto_count"] = len(report["pareto"])


def _break_metric(report):
    del report["pareto"][0]["metrics"]["recall_at_10"]


def _out_of_range_recall(report):
    report["pareto"][0]["metrics"]["recall_at_10"] = 1.2


def _failed_candidate(report):
    report["failed"] = 1
    report["passed"] -= 1


@pytest.mark.parametrize(
    ("mutate", "needle"),
    [
        (_set_unknown_receipt_status, "unsupported lane receipt status"),
        (_remove_pareto, "pareto"),
        (_break_pareto_count, "pareto_count"),
        (_remove_default_lane, "default lane"),
        (_break_metric, "recall_at_10"),
        (_out_of_range_recall, "recall_at_10"),
        (_failed_candidate, "failed candidates"),
    ],
)
def test_malformed_receipts_fail_closed(tmp_path, monkeypatch, mutate, needle):
    module, root = _temp_tree(tmp_path, monkeypatch)
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report = _load_json(report_path)
    mutate(report)
    report_path.write_text(json.dumps(report), encoding="utf-8")

    with pytest.raises(module.FrameError, match=needle):
        module.build_payload(root)
    assert module.main(["--quiet"]) == 1


def test_site_prebuild_and_ci_check_the_frame():
    package = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    prebuild = package["scripts"]["prebuild"]
    assert "scripts/live_frame.py --check" in prebuild
    assert prebuild.index("scripts/live_frame.py --check") < prebuild.index("npm ci --prefix web")
    workflow = (ROOT / ".github" / "workflows" / "test.yml").read_text(encoding="utf-8")
    assert "scripts/live_frame.py --check" in workflow


def test_invalid_json_receipt_fails_closed(tmp_path, monkeypatch):
    module, root = _temp_tree(tmp_path, monkeypatch)
    report_path = root / "labs" / "data" / "lane_real_report.json"
    report_path.write_text("{", encoding="utf-8")
    with pytest.raises(module.FrameError, match="not valid JSON"):
        module.build_payload(root)
    assert module.main(["--check", "--quiet"]) == 1
