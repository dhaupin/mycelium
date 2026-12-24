"""The lane planner ranks untried specs from local evidence and skips duplicates."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from mycelium.store.lane_spec import LaneSpec

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "experiments" / "lane_plan.py"


def _module():
    spec = importlib.util.spec_from_file_location("lane_plan", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    module.loader = spec
    spec.loader.exec_module(module)
    return module


def _lane(lane_id: str) -> dict:
    spec = LaneSpec.from_lane_id(lane_id)
    return {"lane_id": lane_id, "spec_hash": spec.spec_hash()}


def _fixture(tmp_path):
    d4_known = _lane("d4.v1.d64.b4.q2")
    e8_known = _lane("e8.v1.d64.b8.q6.r5")
    d4_issue = _lane("d4.v1.d64.b4.q3")
    e8_issue = _lane("e8.v1.d64.b8.q7.r5")
    e8_pr = _lane("e8.v1.d64.b8.q7.r4")
    e8_negative = _lane("e8.v1.d64.b8.q6.r6")

    scores = tmp_path / "scores.jsonl"
    scores.write_text(
        "\n".join(
            json.dumps(
                {
                    **row,
                    "status": "ok",
                    "metrics": {"bytes_per_code": 16, "mse": 1.0, "self_hit": 1.0},
                }
            )
            for row in (d4_known, e8_known)
        )
        + "\n",
        encoding="utf-8",
    )
    report = tmp_path / "report.json"
    report.write_text(json.dumps({"pareto": []}), encoding="utf-8")
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps({"rows": []}), encoding="utf-8")
    negative = tmp_path / "negative.json"
    negative.write_text(
        json.dumps({"results": [{"id": "fixture", "lane_id": e8_negative["lane_id"]}]}),
        encoding="utf-8",
    )
    issues = tmp_path / "issues.json"
    issues.write_text(
        json.dumps(
            [
                {
                    "title": f"Lane result: {d4_issue['lane_id']}",
                    "body": f"Task ID: T999-OPS-AAAAA\nlane {d4_issue['lane_id']}\n"
                    + e8_issue["spec_hash"],
                    "command": "touch /tmp/lane-plan-must-not-run",
                }
            ]
        ),
        encoding="utf-8",
    )
    prs = tmp_path / "prs.json"
    prs.write_text(
        json.dumps([{"title": f"Try {e8_pr['lane_id']}", "body": ""}]),
        encoding="utf-8",
    )
    return {
        "scores": scores,
        "report": report,
        "candidates": candidates,
        "negative": negative,
        "issues": issues,
        "prs": prs,
        "d4_known": d4_known,
        "e8_known": e8_known,
        "d4_issue": d4_issue,
        "e8_issue": e8_issue,
        "e8_pr": e8_pr,
        "e8_negative": e8_negative,
    }


def test_planner_excludes_known_negative_issue_and_pr_lanes(tmp_path):
    module = _module()
    paths = _fixture(tmp_path)
    plan = module.build_plan(
        dims=[64],
        limit=100,
        scores_path=paths["scores"],
        report_path=paths["report"],
        candidates_path=paths["candidates"],
        negative_path=paths["negative"],
        issues_files=[paths["issues"]],
        prs_files=[paths["prs"]],
    )
    ids = {row["lane_id"] for row in plan["rows"]}
    assert len(ids) == len(plan["rows"])
    for key in ("d4_known", "e8_known", "d4_issue", "e8_issue", "e8_pr", "e8_negative"):
        assert paths[key]["lane_id"] not in ids, key
    assert "e8.v1.d64.b8.q6.r7" in ids
    row = next(r for r in plan["rows"] if r["lane_id"] == "e8.v1.d64.b8.q6.r7")
    assert row["nearest_known"] == "e8.v1.d64.b8.q6.r5"
    assert row["nearest_known_frontier"] is True
    assert row["suggested_command"].startswith("python -m experiments.lane_worker")
    assert "fixed-64" in row["suggested_command"]


def test_planner_is_deterministic_and_keeps_control_lanes_untried(tmp_path):
    module = _module()
    paths = _fixture(tmp_path)
    kwargs = dict(
        dims=[64],
        limit=10,
        scores_path=paths["scores"],
        report_path=paths["report"],
        candidates_path=paths["candidates"],
        negative_path=paths["negative"],
        issues_files=[paths["issues"]],
        prs_files=[paths["prs"]],
    )
    first = module.build_plan(**kwargs)
    second = module.build_plan(**kwargs)
    assert first == second

    empty_scores = tmp_path / "empty.jsonl"
    empty_scores.write_text("", encoding="utf-8")
    control_only = tmp_path / "control.json"
    control_only.write_text(
        json.dumps(
            {
                "results": [
                    {
                        "id": "control-only",
                        "control": {
                            "lane_id": "e8.v1.d64.b8.q6.r5",
                            "profile": "fixed-128",
                            "matched": True,
                        },
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    plan = module.build_plan(
        dims=[64],
        limit=100,
        scores_path=empty_scores,
        report_path=paths["report"],
        candidates_path=paths["candidates"],
        negative_path=control_only,
    )
    assert "e8.v1.d64.b8.q6.r5" in {row["lane_id"] for row in plan["rows"]}


def test_cli_is_data_only_json_and_does_not_run_export_commands(tmp_path):
    paths = _fixture(tmp_path)
    sentinel = Path("/tmp/lane-plan-must-not-run")
    sentinel.unlink(missing_ok=True)
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--dim",
            "64",
            "--limit",
            "3",
            "--json",
            "--scores",
            str(paths["scores"]),
            "--report",
            str(paths["report"]),
            "--candidates",
            str(paths["candidates"]),
            "--negative",
            str(paths["negative"]),
            "--issues-file",
            str(paths["issues"]),
            "--prs-file",
            str(paths["prs"]),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    plan = json.loads(completed.stdout)
    assert plan["schema"] == "mycelium-lane-plan@1"
    assert len(plan["rows"]) == 3
    assert not sentinel.exists()


def test_cli_rejects_an_invalid_export(tmp_path, capsys):
    module = _module()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    code = module.main(["--dim", "64", "--issues-file", str(bad)])
    assert code == 2
    assert "cannot read export" in capsys.readouterr().err
