"""Public site data and the transitional legacy copy."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "web" / "public"
DIST = ROOT / "web" / "dist"


def test_task_manifest_ships_from_public():
    task = json.loads((PUBLIC / "task-manifest.json").read_text(encoding="utf-8"))
    assert task["schema"] == "mycelium-lane-task@1"
    assert task["enabled"] is True
    assert task["network"] is False
    assert len(task["lanes"]) == 56
    body = {key: value for key, value in task.items() if key != "manifest_sha256"}
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(canonical).hexdigest() == task["manifest_sha256"]


def test_community_public_artifacts_match_the_pointer():
    base = PUBLIC / "data" / "community"
    pointer = json.loads((base / "community.manifest.json").read_text(encoding="utf-8"))
    snapshot = base / "community.mycs"
    assert pointer["snapshot"] == "community.mycs"
    assert snapshot.is_file()
    assert snapshot.stat().st_size == pointer["snapshot_bytes"]
    assert (base / "community_receipt.json").is_file()


def test_public_lane_and_scale_receipts_are_present():
    for name in (
        "lane_sweep_report.json",
        "lane_real_report.json",
        "lane_promotion_vote.json",
        "succession_report.json",
        "browser_bench_example.json",
        "s2_baselines.json",
    ):
        assert (PUBLIC / "data" / name).is_file(), name


@pytest.mark.parametrize(
    "source",
    sorted(path for path in (PUBLIC / "data").rglob("*") if path.is_file()),
    ids=lambda path: str(path.relative_to(PUBLIC / "data")),
)
def test_legacy_dist_data_matches_public_source(source: Path):
    target = DIST / "data" / source.relative_to(PUBLIC / "data")
    assert target.is_file(), f"missing legacy copy of {source}"
    assert target.read_bytes() == source.read_bytes()
