"""Static checks for the committed candidate ledger and /lanes board."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABS_LEDGER = ROOT / "labs/data/codec_candidates.json"
WEB_LEDGER = ROOT / "web/public/data/codec_candidates.json"
LANES_PAGE = ROOT / "web/src/pages/Lanes.jsx"
SCHEMA = "mycelium-codec-candidates@1"


def test_committed_ledger_is_present_and_byte_identical_to_web_copy():
    assert LABS_LEDGER.exists()
    assert WEB_LEDGER.exists()
    assert LABS_LEDGER.read_bytes() == WEB_LEDGER.read_bytes()
    ledger = json.loads(LABS_LEDGER.read_text(encoding="utf-8"))
    assert ledger["schema"] == SCHEMA
    assert isinstance(ledger["description"], str) and ledger["description"]
    assert isinstance(ledger["generated_by"], str) and ledger["generated_by"]
    assert isinstance(ledger["policy"], str) and "default" in ledger["policy"].lower()
    rows = ledger["rows"]
    pareto = ledger["pareto"]
    summary = ledger["summary"]
    assert isinstance(rows, list)
    assert isinstance(pareto, list)
    assert summary["accepted"] == len(rows)
    assert set(summary) >= {"accepted", "rejected", "duplicates", "input_files"}
    seen = set()
    for row in rows:
        assert row["verified_status"] == "reproduced"
        assert row["promotion_status"] == "not-promoted"
        assert row["bench_backend"] in ("compute", "store")
        assert row["corpus_profile"]
        assert row["metrics"]["bytes_per_code"] >= 1
        assert row["sources"]
        for source in row["sources"]:
            assert not source.startswith("/")
        key = (
            row["spec_hash"],
            row["corpus_profile"],
            row["corpus_hash"],
            row["bench_backend"],
            row["search_profile"],
        )
        assert key not in seen
        seen.add(key)
    for entry in pareto:
        assert entry["lane_id"]
        assert entry["corpus_profile"]
        assert entry["bench_backend"] in ("compute", "store")
        assert "bytes_per_code" in entry
        assert "mse" in entry
        assert "recall_at_10" in entry


def test_lanes_page_renders_verified_candidate_and_pareto_sections():
    source = LANES_PAGE.read_text(encoding="utf-8")
    assert "/data/codec_candidates.json" in source
    assert "Verified candidate ledger" in source
    assert "Pareto frontier" in source
    assert "not-promoted" in source
    assert "does not promote" in source
    assert "does not upload data" in source
    assert 'data-testid="codec-candidate-ledger"' in source
    assert 'data-testid="codec-pareto"' in source
    # Existing leaderboard content stays in place.
    assert "Synthetic fixed corpus (T33)" in source
    assert "Real-corpus holdout" in source
    assert "Live lane frame" in source
