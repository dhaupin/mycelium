"""T461-OPS-63WPQ: range claims and report cleanup stay honest."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "labs" / "data" / "engine_claim_cleanup_t461_63wpq.json"
REPORT = ROOT / "labs" / "reports" / "T461_OPS_63WPQ_CLAIM_CLEANUP.md"


def _data() -> dict:
    return json.loads(RECEIPT.read_text())


def _overlap(left: list[float], right: list[float]) -> bool:
    return max(min(left), min(right)) <= min(max(left), max(right))


def test_retained_claims_have_non_overlapping_ranges():
    data = _data()
    assert data["task"] == "T461-OPS-63WPQ"
    assert data["retained"]
    for claim in data["retained"]:
        assert claim["ratio"] > 1, claim["id"]
        assert not _overlap(
            claim["baseline_range"], claim["candidate_range"]
        ), claim["id"]
        assert claim["report"] in {
            "labs/reports/T455_PERF_77FYF_ORDERED_FIRST_READ.md",
            "labs/reports/T454_PERF_CK65X_POINT_READ.md",
            "labs/reports/T452_PERF_GCFV8_TXN_COMMIT.md",
            "labs/reports/T458_PERF_FB6D3_UPDATE_DELETE_PUSHDOWN.md",
            "labs/reports/T459_PERF_3A8K7_TRANSACTION_SCAN.md",
            "labs/reports/T460_PERF_0PBFP_FILTER_COMPILE.md",
            "labs/reports/T461_PERF_4CAAA_TRANSACTION_SCAN_LIMIT.md",
            "labs/reports/T462_PERF_56D3A_COMPOUND_COUNT.md",
            "labs/reports/T463_PERF_Y5D3C_SQL_SCAN_LIMIT.md",
            "labs/reports/T458_T460_ENGINE_INTEGRATED_PERF.md",
        }


def test_dropped_claims_overlap_and_are_not_in_reports():
    data = _data()
    assert data["dropped"]
    for item in data["dropped"]:
        assert item["action"] == "dropped", item["id"]
        assert _overlap(
            item["baseline_range"], item["candidate_range"]
        ), item["id"]
        text = (ROOT / item["report"]).read_text()
        for phrase in [item["claim_phrase"], *item["forbidden_phrases"]]:
            assert phrase not in text, (item["id"], phrase)


def test_cleanup_report_lists_every_audited_receipt():
    data = _data()
    assert REPORT.exists()
    text = REPORT.read_text()
    for receipt in data["audited_receipts"]:
        assert receipt in text, receipt
    for item in data["dropped"]:
        assert item["id"] in text, item["id"]
