"""T49: cross-language gate for the 7+5 lane over portable shards.

Reads the committed report produced by
``python -m experiments.vant_shard_75_parity``. The probe exports a 4-shard
``MYCS3`` set from Python, has Node load the manifest and fan out global top-k,
and re-reads every shard in Python for a full-field comparison.
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "labs/reports/vant_shard_75_parity.json"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def test_lane_and_manifest_are_7_plus_5_e8():
    report = _report()
    assert report["schema"] == "mycelium-shard-75-parity@1"
    assert report["contract"] == "shard"
    assert report["lane"] == "e8.v1.d64.b8.q7.r5"
    assert report["base_bits"] == 7
    assert report["residual_bits"] == 5
    assert report["shards"] == 4
    assert report["manifest"]["schema"] == "mycelium-shard-portable@1"
    assert report["manifest"]["storage"]["compact_bits"] == 7
    assert report["manifest"]["storage"]["residual_bits"] == 5


def test_verdict_is_parity_with_no_failed_checks():
    report = _report()
    assert report["verdict"] == "parity"
    assert [name for name, ok in report["checks"].items() if not ok] == []


def test_every_shard_matches_python_and_node():
    report = _report()
    assert len(report["per_shard"]) == 4
    assert sum(report["distribution"]) == report["vectors"] == 128
    for shard in report["per_shard"]:
        python, node = shard["python"], shard["node"]
        assert python["count"] == node["count"]
        assert python["codec"] == node["codec"] == "packed-residual-e8"
        assert python["code_nbytes"] == node["code_nbytes"] == 101
        assert python["base_bits"] == 7 and python["residual_bits"] == 5
        assert node["checksum"] == "sha256"
        assert python["file_sha256"] == node["file_sha256"] == node["manifest_sha256"]
        assert python["codes_sha256"] == node["codes_sha256"]


def test_global_top_k_merges_across_shards():
    report = _report()
    assert report["match"]["top_k_ids"] is True
    assert report["match"]["top_k_max_distance_delta"] < 1e-4
    assert report["python"]["top_k_ids"] == report["node"]["top_k_ids"]
    assert report["python"]["keys_sha256"] == report["node"]["keys_sha256"]
    assert report["python"]["payloads_sha256"] == report["node"]["payloads_sha256"]
    # A per-shard winner list would be shorter than 10 hits for most queries.
    assert all(len(ids) == 10 for ids in report["node"]["top_k_ids"])


def test_missing_shard_fails_closed():
    report = _report()
    broken = report["broken"]["missing_shard"]
    assert broken["rejected"] is True
    assert "missing shard" in broken["error"].lower()
    assert broken["python_per_shard_still_reads"] is True


def test_mixed_lane_shard_fails_closed():
    report = _report()
    broken = report["broken"]["wrong_lane"]
    assert broken["rejected"] is True
    assert "lane mismatch" in broken["error"].lower()
    assert "base_bits=6" in broken["error"]
    assert "storage.compact_bits=7" in broken["error"]
    assert report["checks"]["mixed_lane_rejected"] is True
