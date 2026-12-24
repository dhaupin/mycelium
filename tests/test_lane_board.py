"""Source and data checks for the verified-results and lane-floor board sections."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/lane_evidence.py"
LANES = ROOT / "web/src/pages/Lanes.jsx"
IDEAS = ROOT / "web/src/pages/Ideas.jsx"
LABS_LEDGER = ROOT / "labs/data/verified_lane_results.json"
WEB_LEDGER = ROOT / "web/public/data/verified_lane_results.json"
FRONTIER = ROOT / "web/public/data/lane_frontier.json"


def _evidence_module():
    spec = importlib.util.spec_from_file_location("lane_evidence_board_mod", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_committed_verified_ledger_is_valid_and_copied_to_web():
    assert LABS_LEDGER.is_file()
    assert WEB_LEDGER.is_file()
    assert LABS_LEDGER.read_bytes() == WEB_LEDGER.read_bytes()
    payload = json.loads(LABS_LEDGER.read_text(encoding="utf-8"))
    assert payload["schema"] == "mycelium-verified-lane-results@1"
    assert isinstance(payload["results"], list)
    report = _evidence_module().check_ledger_files()
    assert report["valid"] is True, report["errors"]


def test_lanes_page_publishes_verified_results_and_floor_cost():
    source = LANES.read_text(encoding="utf-8")
    for needle in (
        "const VERIFIED_URL = '/data/verified_lane_results.json'",
        "const FRONTIER_URL = '/data/lane_frontier.json'",
        "fetch(VERIFIED_URL)",
        "fetch(FRONTIER_URL)",
        "Verified lane results",
        "Rate floor and search cost",
        "verified-results-list",
        "lane-frontier-floor",
        "attestation proof",
        "trusted commit",
        "/issues/",
        "/commit/",
        "rate_floor_ratio",
        "within_budget",
        "bytes_per_code",
        "search_ms",
        "RF-1",
    ):
        assert needle in source, needle
    assert "site.repo" in source
    assert "verified_lane_results.json" in source
    assert "lane_frontier.json" in source


def test_ideas_page_publishes_verified_results_without_unsafe_literals():
    source = IDEAS.read_text(encoding="utf-8")
    for needle in (
        "const VERIFIED_URL = '/data/verified_lane_results.json'",
        "fetch(VERIFIED_URL)",
        "Verified lane results",
        "ideas-verified-results",
        "attestation proof",
        "trusted commit",
        "not workflow-attested results",
        "/issues/",
        "/commit/",
    ):
        assert needle in source, needle
    lowered = source.lower()
    for forbidden in ("http://", "https://", "navigator.sendbeacon", "xmlhttprequest", "<form", 'type="file"'):
        assert forbidden not in lowered, forbidden


def test_frontier_payload_shape_when_present():
    if not FRONTIER.is_file():
        return
    payload = json.loads(FRONTIER.read_text(encoding="utf-8"))
    assert payload["schema"] == "mycelium-lane-frontier@1"
    assert isinstance(payload.get("budget_ms"), (int, float))
    rows = payload.get("rows")
    assert isinstance(rows, list) and rows
    for row in rows:
        for field in (
            "lane_id",
            "bytes_per_code",
            "mse",
            "search_ms",
            "floor_bits",
            "rate_floor_ratio",
            "within_budget",
        ):
            assert field in row, (row.get("lane_id"), field)
        assert isinstance(row["within_budget"], bool)
        assert row["bytes_per_code"] > 0
        assert row["floor_bits"] > 0
        assert row["rate_floor_ratio"] > 1
