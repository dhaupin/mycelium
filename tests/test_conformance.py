"""Phase 0 cross-language conformance gate.

Runs the same golden corpus through the Python codec, the Node snapshot codec,
and the browser lane codec, then proves every byte region is sensitive to a
one-byte change. Requires Node on PATH; the Node and browser halves are skipped
without it.

Reproduce:

    python -m experiments.conformance
    python -m pytest tests/test_conformance.py -q
"""

from __future__ import annotations

import json

import pytest

from experiments.conformance import corpus, harness, spec

pytestmark = pytest.mark.skipif(
    not harness.node_available(), reason="node is required for cross-language parity"
)


@pytest.fixture(scope="module")


def report() -> dict:
    return harness.run()


def test_corpus_is_small_and_complete():
    corpus_data = corpus.load_corpus()
    assert corpus_data["schema"] == "mycelium-conformance-corpus@1"
    assert set(corpus_data["lanes"]) == {
        "e8_6_5",
        "e8_7_5",
        "d4_6",
        "e8_hp_6_10",
        "e8_e8_6_10",
    }
    assert corpus_data["dim"] == 64
    assert corpus_data["count"] == len(corpus_data["keys"]) == 6
    assert len(corpus_data["vectors"]) == corpus_data["count"]
    total = sum(
        path.stat().st_size for path in corpus.GOLDEN_DIR.iterdir() if path.is_file()
    )
    assert total < 64 * 1024, f"golden corpus is too large: {total} bytes"
    for lane in corpus_data["lanes"].values():
        assert (corpus.GOLDEN_DIR / lane["snapshot"]).is_file()
    assert (corpus.GOLDEN_DIR / corpus_data["delta"]["file"]).is_file()


def test_high_recall_lanes_are_present():
    lanes = corpus.load_corpus()["lanes"]
    expected = {
        "e8_hp_6_10": ("packed-residual-e8-hp", "e8-hp.v1.d64.b8.q6.r10", 133),
        "e8_e8_6_10": ("packed-residual-e8-e8", "e8-e8.v1.d64.b8.q6.r10", 134),
    }
    for name, (codec, lane_id, code_nbytes) in expected.items():
        lane = lanes[name]
        assert lane["codec"] == codec
        assert lane["lane_id"] == lane_id
        assert lane["code_nbytes"] == code_nbytes
        assert lane["base_bits"] == 6
        assert lane["residual_bits"] == 10
        assert len(lane["codes_hex"]) == 6


def test_python_matches_golden(report):
    for name, meta in corpus.load_corpus()["lanes"].items():
        lane = report["python"]["lanes"][name]
        assert lane["codes_sha256"] == meta["codes_sha256"]
        assert lane["decoded_sha256"] == meta["decoded_sha256"]
        assert lane["codec"] == meta["codec"]
        assert lane["code_nbytes"] == meta["code_nbytes"]
        assert lane["count"] == 6
        assert lane["reencode_matches_golden"] is True
        assert lane["fit_max_delta"] == 0.0


def test_node_matches_golden(report):
    for name, meta in corpus.load_corpus()["lanes"].items():
        lane = report["node"]["lanes"][name]
        assert lane["codes_sha256"] == meta["codes_sha256"]
        assert lane["decoded_sha256"] == meta["decoded_sha256"]
        assert lane["codec"] == meta["codec"]
        assert lane["code_nbytes"] == meta["code_nbytes"]
        assert lane["checksum"] == "sha256"
        snapshot = report["node"]["snapshots"][name]
        assert snapshot["sha256"] == meta["snapshot_sha256"]
        assert snapshot["manifest_sha256"] == meta["manifest_sha256"]


def test_browser_matches_golden(report):
    for name, meta in corpus.load_corpus()["lanes"].items():
        lane = report["browser"]["lanes"][name]
        assert lane["codes_sha256"] == meta["codes_sha256"]
        assert lane["decoded_sha256"] == meta["decoded_sha256"]
        assert lane["codec"] == meta["codec"]
        assert lane["code_nbytes"] == meta["code_nbytes"]
        assert lane["lane_id"] == meta["lane_id"]


def test_high_recall_lanes_agree_across_runtimes(report):
    lanes = corpus.load_corpus()["lanes"]
    for name in ("e8_hp_6_10", "e8_e8_6_10"):
        meta = lanes[name]
        python = report["python"]["lanes"][name]
        node = report["node"]["lanes"][name]
        browser = report["browser"]["lanes"][name]
        assert python["codes_sha256"] == node["codes_sha256"] == browser["codes_sha256"]
        assert (
            python["decoded_sha256"]
            == node["decoded_sha256"]
            == browser["decoded_sha256"]
        )
        assert python["lane_id"] == node["lane_id"] == browser["lane_id"] == meta["lane_id"]
        assert python["code_nbytes"] == node["code_nbytes"] == browser["code_nbytes"]
        assert python["top_k"] == node["top_k"] == browser["top_k"]
        assert node["codes_sha256"] == meta["codes_sha256"]
        assert node["decoded_sha256"] == meta["decoded_sha256"]
        assert report["node"]["reencode"][name]["codes_sha256"] == meta["codes_sha256"]


def test_all_three_agree_beyond_top_one(report):
    for name in corpus.load_corpus()["lanes"]:
        python = report["python"]["lanes"][name]
        node = report["node"]["lanes"][name]
        browser = report["browser"]["lanes"][name]
        assert python["codes_sha256"] == node["codes_sha256"] == browser["codes_sha256"]
        assert (
            python["decoded_sha256"]
            == node["decoded_sha256"]
            == browser["decoded_sha256"]
        )
        assert python["top_k"] == node["top_k"] == browser["top_k"]
        assert python["lane_id"] == node["lane_id"] == browser["lane_id"]
        assert python["keys"] == node["keys"] == corpus.load_corpus()["keys"]
        assert python["payloads"] == node["payloads"] == corpus.load_corpus()["payloads"]


def test_envelope_bytes_are_reproducible(report):
    for name, meta in corpus.load_corpus()["lanes"].items():
        snapshot = report["node"]["snapshots"][name]
        assert snapshot["rebuild_matches"] is True
        assert snapshot["rebuild_sha256"] == meta["snapshot_sha256"]
        # The canonical builder is independent of the product writer, so a
        # matching digest means both implement the same framing.
        raw = corpus.snapshot_path(corpus.load_corpus(), name).read_bytes()
        parts = spec.split_snapshot(raw)
        assert spec.sha256_hex(spec.build_snapshot(parts["manifest_zlib"], parts["codes"])) == meta["snapshot_sha256"]


def test_delta_bytes_and_crc_agree(report):
    corpus_data = corpus.load_corpus()
    python = report["python"]["delta"]
    node = report["node"]["delta"]
    assert python["sha256"] == node["sha256"] == corpus_data["delta"]["sha256"]
    assert python["bytes"] == node["bytes"] == corpus_data["delta"]["bytes"]
    assert python["version"] == node["version"] == 3
    assert python["deletes"] == node["deletes"] == 1
    assert python["records"] == node["records"]
    assert node["write_matches"] is True
    assert [record["op"] for record in python["records"]] == [1, 1, 2, 1]


SNAPSHOT_MUTATIONS = [
    "header_magic",
    "header_length",
    "manifest_byte",
    "packed_code",
    "checksum",
    "truncated",
    "manifest_byte_nochecksum",
]


@pytest.mark.parametrize("name", SNAPSHOT_MUTATIONS)


def test_snapshot_one_byte_mutations_are_rejected(report, name):
    python = report["mutations"]["python"]["snapshot"][name]
    node = report["mutations"]["node"]["snapshot"][name]
    assert python["rejected"] is True, python
    assert node["rejected"] is True, node


@pytest.mark.parametrize("name", ["delta_magic", "delta_frame", "delta_crc", "delta_truncated"])


def test_delta_one_byte_mutations_are_rejected(report, name):
    python = report["mutations"]["python"]["delta"][name]
    node = report["mutations"]["node"]["delta"][name]
    assert python["rejected"] is True, python
    assert node["rejected"] is True, node


def test_unchecksummed_packed_code_change_is_caught_by_decoded_vectors(tmp_path):
    corpus_data = corpus.load_corpus()
    raw = corpus.snapshot_path(corpus_data, harness.MUTATION_LANE).read_bytes()
    mutated = spec.snapshot_mutations(raw)["packed_code_nochecksum"]
    assert not mutated.startswith(spec.SNAPSHOT_MAGIC)
    path = tmp_path / "mutated.mycs"
    path.write_bytes(mutated)
    receipt = corpus.python_lane_receipt(corpus_data, harness.MUTATION_LANE, path=path)
    meta = corpus_data["lanes"][harness.MUTATION_LANE]
    assert receipt["codes_sha256"] != meta["codes_sha256"]
    assert receipt["decoded_sha256"] != meta["decoded_sha256"]
    assert receipt["code_nbytes"] == meta["code_nbytes"]


def test_every_snapshot_region_moves_the_file_digest():
    corpus_data = corpus.load_corpus()
    raw = corpus.snapshot_path(corpus_data, harness.MUTATION_LANE).read_bytes()
    golden = corpus_data["lanes"][harness.MUTATION_LANE]["snapshot_sha256"]
    for name, data in spec.snapshot_mutations(raw).items():
        if name.endswith("_nochecksum"):
            continue
        assert spec.sha256_hex(data) != golden, name
    for name, data in spec.delta_mutations(
        (corpus.GOLDEN_DIR / corpus_data["delta"]["file"]).read_bytes()
    ).items():
        assert spec.sha256_hex(data) != corpus_data["delta"]["sha256"], name


def test_shard_fanout_and_manifest_integrity(report):
    shards = report["shards"]
    loaded = shards["node"]["loaded"]
    assert loaded["schema"] == "mycelium-shard-portable@1"
    assert loaded["count"] == 6
    assert sum(loaded["per_shard"]) == 6
    assert [set(row) for row in loaded["top_k"]] == [
        set(row) for row in shards["python_top_k"]
    ]
    shard_of = shards["shard_of"]
    spans = [len({shard_of[key] for key in row}) for row in shards["python_top_k"]]
    assert max(spans) > 1, "global top-k never merged more than one shard"
    assert shards["manifest_mutation"]["rejected"] is True
    assert shards["node"]["manifest_mutation"]["rejected"] is True
    assert shards["missing_shard"]["rejected"] is True
    assert shards["node"]["missing_shard"]["rejected"] is True


def test_node_padded_base_bits_invariant(report):
    drift = report["format_invariants"][0]
    assert drift["id"] == "node-padded-base-bits"
    assert drift["dim"] == 16
    assert drift["python_encodes"] is True
    assert drift["python_code_nbytes"] == 29
    # Either branch is accepted: Node refuses with a base-packing error, or it
    # encodes exactly the same padded bytes as Python.
    assert drift["agrees"] is True, drift
    if drift["node_rejected"]:
        assert drift["status"] == "refused"
        assert "base packing" in drift["node_error"]
    else:
        assert drift["status"] == "same-bytes"
        assert drift["node_codes_sha256"] == drift["python_codes_sha256"]


def test_product_writer_matches_golden_codes(report):
    product = report["product_writer"]
    lane = corpus.load_corpus()["lanes"]["e8_7_5"]
    assert product["codes_match_golden"] is True
    assert product["codes_sha256"] == lane["codes_sha256"]
    assert product["manifest_matches_golden_within_float32"] is True
    assert product["builder_reproduces_product_file"] is True
    assert product["node"]["codes_sha256"] == lane["codes_sha256"]
    assert product["node"]["codec"] == lane["codec"]
    assert product["node"]["count"] == 6


def test_verdict_is_parity(report):
    assert report["verdict"] == "parity", report["failures"]
    assert report["failures"] == []
    assert all(report["checks"].values())


def test_committed_report_matches_live_run(report):
    committed = json.loads(harness.REPORT_JSON.read_text(encoding="utf-8"))
    assert committed == report, (
        "labs/reports/conformance_phase0.json is stale; "
        "run python -m experiments.conformance"
    )


def test_browser_probe_uses_the_committed_browser_codec():
    source = harness.BROWSER_PROBE.read_text(encoding="utf-8")
    assert "web/public/js/lane-codec.mjs" in source
