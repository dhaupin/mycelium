"""T75: cross-language parity gate for the 7+5 E8 lane.

Reads the committed report produced by ``python -m experiments.vant_75_parity``.
The probe builds a Python MYCS3 fixture, has Node read/search it, then has Node
append a batch and tombstone-delete ids and compact back to disk; Python reads
both Node outputs back and compares the full record.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/reports/vant_75_parity.json"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def test_lane_is_7_plus_5_e8():
    report = _report()
    assert report["lane"] == "e8.v1.d64.b8.q7.r5"
    assert report["base_bits"] == 7
    assert report["residual_bits"] == 5
    assert report["base"]["manifest_code_nbytes"] == 101
    assert report["base"]["python"]["codec"] == "packed-residual-e8"


def test_verdict_is_parity_with_no_failed_checks():
    report = _report()
    assert report["verdict"] == "parity"
    assert [name for name, ok in report["checks"].items() if not ok] == []


def test_base_read_matches_and_decodes_the_true_vector():
    report = _report()
    base = report["base"]
    assert base["python"]["count"] == base["node"]["count"] == 128
    assert base["python"]["code_nbytes"] == base["node"]["code_nbytes"] == 101
    assert base["python"]["checksum"] == base["node"]["checksum"] == "sha256"
    assert base["python"]["file_bytes"] == base["node"]["file_bytes"]
    for field in ("codes_sha256", "keys_sha256", "payloads_sha256"):
        assert base["python"][field] == base["node"][field]
    assert base["match"]["top_k_ids"] is True
    assert base["match"]["top_k_max_distance_delta"] < 0.01
    self_hit = base["python"]["top_k"][0]["hits"][0]
    assert self_hit["id"] == "base-000"
    # Guards the flattened base_center reshape regression: a mis-decoded code
    # reconstructs the stored vector roughly 0.9 away instead of ~1e-5.
    assert self_hit["distance"] < 0.01


def test_batch_append_and_tombstone_delete_round_trip():
    report = _report()
    delta = report["delta"]
    assert delta["appended"] == 8
    assert delta["tombstoned"] == 5
    assert delta["removed"] == 4
    assert delta["python_count"] == delta["node_count"] == 132
    assert delta["keys_match"] and delta["payloads_match"] and delta["codes_match"]
    assert delta["delta_records"] == delta["node_delta_records"] == 13
    assert delta["delta_deletes"] == delta["node_delta_deletes"] == 5
    assert delta["deleted_absent"] and delta["ghost_absent"]

    saved = report["saved"]
    assert saved["python_count"] == saved["node_count"] == 132
    assert saved["codec_match"] and saved["code_nbytes_match"]
    assert saved["checksum_match"] and saved["file_bytes_match"]
    assert saved["codes_match"] and saved["keys_match"] and saved["payloads_match"]
    assert saved["top_k_ids"] is True
    assert saved["deleted_absent"] and saved["appended_present"]
    assert saved["missing_appends"] == []


def test_truncation_and_checksum_flip_are_rejected():
    report = _report()
    broken = report["broken"]
    assert broken["truncated"]["rejected"] is True
    assert broken["bitflip"]["rejected"] is True
    assert "truncated" in broken["truncated"]["error"].lower()
    assert "checksum" in broken["bitflip"]["error"].lower()
    assert report["checks"]["broken_python_truncated"] is True
    assert report["checks"]["broken_python_bitflip"] is True
