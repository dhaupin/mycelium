"""T278 high-recall evidence harness tests (fast, no full artifact run)."""

from __future__ import annotations

import json
import shutil

import numpy as np
import pytest

from experiments import high_recall_evidence as evidence
from experiments.near_exact_holdout import _fold_from_arrays, _sha256_arrays
from mycelium.store.codec_registry import make_codec
from mycelium.store.lane_spec import LaneSpec


def _fake_rows(config_id: str, lane_id: str, bytes_per_code: int, mse: float):
    return [
        {
            "config_id": config_id,
            "lane_id": lane_id,
            "bytes_per_vector": bytes_per_code,
            "n_queries": 10,
            "k": 10,
            "top10_hits": 100,
            "top1_hits": 10,
            "zero_miss_queries": 10,
            "missed_queries": 0,
            "missed_neighbors": 0,
            "exact_order_queries": 9,
            "exact_order_failures": 1,
            "mse": mse,
        }
    ]


def test_sift_loader_uses_deterministic_subset_and_recomputes_truth(tmp_path):
    # Optional HDF5 fixture test needs h5py; skip this test when h5py is absent.
    h5py = pytest.importorskip("h5py")
    path = tmp_path / "sift-small.hdf5"
    rng = np.random.default_rng(31)
    train = rng.normal(size=(320, 16)).astype(np.float32)
    test = rng.normal(size=(60, 16)).astype(np.float32)
    with h5py.File(path, "w") as handle:
        handle.create_dataset("train", data=train)
        handle.create_dataset("test", data=test)

    corpus = evidence.load_sift_corpus(path, fast=True)
    assert corpus["id"] == "sift"
    assert corpus["dim"] == 16
    assert len(corpus["folds"]) == 1
    fold = corpus["folds"][0]
    meta = fold["meta"]
    assert meta["source"] == "sift1m-hdf5-subset"
    assert meta["train_rows"] == 300
    assert meta["query_rows"] == 50
    assert meta["full_train_rows"] == 320
    assert meta["full_test_rows"] == 60
    assert corpus["source_meta"]["stored_neighbors_used"] is False
    assert corpus["source_meta"]["subset"] is True

    distances = np.sum(
        (fold["queries"][:, None, :] - fold["train"][None, :, :]) ** 2, axis=2
    )
    expected = np.argsort(distances, axis=1, kind="stable")[:, :10]
    assert np.array_equal(fold["truth"], expected)
    assert fold["truth"].shape == (50, 10)

    second = evidence.load_sift_corpus(path, fast=True)
    second_fold = second["folds"][0]
    assert second_fold["meta"]["train_sha256"] == meta["train_sha256"]
    assert second_fold["meta"]["query_sha256"] == meta["query_sha256"]
    assert np.array_equal(second_fold["truth"], fold["truth"])
    assert len(corpus["source_meta"]["file_sha256"]) == 64

    with pytest.raises(FileNotFoundError):
        evidence.load_sift_corpus(tmp_path / "missing.hdf5", fast=True)


def test_selector_rows_and_findings_schema():
    configs = evidence._build_configs_meta()
    assert len(configs) == 6
    assert {config["kernel"] for config in configs} == {"e8-hp", "e8-e8"}
    expected_64 = {
        "e8-hp": {10: 133, 14: 165, 16: 181},
        "e8-e8": {10: 134, 14: 166, 16: 182},
    }
    for config in configs:
        assert config["lane_id"] == LaneSpec(
            config["kernel"], 64, 6, config["residual_bits"]
        ).lane_id()
        assert config["lane_id_128"] == LaneSpec(
            config["kernel"], 128, 6, config["residual_bits"]
        ).lane_id()
        assert (
            config["bytes_by_dim"]["64"]
            == expected_64[config["kernel"]][config["residual_bits"]]
        )
        codec = make_codec(
            config["codec"], 128, config["base_bits"], config["residual_bits"]
        )
        assert config["bytes_by_dim"]["128"] == int(codec.nbytes)

    rows = []
    for config in evidence.CONFIGS:
        spec64 = evidence.lane_spec_for(config, 64)
        raw64 = _fake_rows(
            config["id"],
            spec64.lane_id(),
            make_codec(
                config["codec"], 64, config["base_bits"], config["residual_bits"]
            ).nbytes,
            1e-9 * config["residual_bits"],
        )
        row64 = evidence._selector_row(
            config, 64, evidence.REAL_ROW_CORPUS, list(evidence.REAL_CORPORA), raw64
        )
        assert row64["opt_in"] is True
        assert row64["corpus"] == evidence.REAL_ROW_CORPUS
        assert row64["corpora"] == list(evidence.REAL_CORPORA)
        assert row64["spec"]["dim"] == 64
        assert row64["metrics"]["bytes_per_code"] == raw64[0]["bytes_per_vector"]
        assert row64["metrics"]["n_queries"] == 10
        assert row64["metrics"]["mse"] == pytest.approx(raw64[0]["mse"], rel=0, abs=1e-15)
        rows.append(row64)
        spec128 = evidence.lane_spec_for(config, 128)
        raw128 = _fake_rows(
            config["id"],
            spec128.lane_id(),
            make_codec(
                config["codec"], 128, config["base_bits"], config["residual_bits"]
            ).nbytes,
            2e-9 * config["residual_bits"],
        )
        row128 = evidence._selector_row(
            config, 128, evidence.SIFT_ROW_CORPUS, [evidence.SIFT_CORPUS], raw128
        )
        assert row128["spec"]["dim"] == 128
        assert row128["corpus"] == evidence.SIFT_ROW_CORPUS
        assert row128["metrics"]["bytes_per_code"] == raw128[0]["bytes_per_vector"]
    assert len(rows) == 6

    sections = {"real-embeddings-64d": [], "sift1m-subset-128d": []}
    for scope, mse_scale in (("real-embeddings-64d", 1e-9), ("sift1m-subset-128d", 2e-9)):
        for width in evidence.WIDTHS:
            hp_id = f"hp_scalar_b6_r{width}"
            e8_id = f"hp_e8_b6_r{width}"
            sections[scope].append(
                {
                    "config_id": hp_id,
                    "lane_id": f"e8-hp.v1.d64.b8.q6.r{width}",
                    "metrics": {
                        "bytes_per_code": 100 + width,
                        "recall_at_10": 0.999,
                        "mse": mse_scale * (17 - width),
                        "zero_miss_queries": 10,
                        "missed_queries": 0,
                        "exact_order_failures": 2 if width < 16 else 0,
                        "n_queries": 10,
                        "top1_hits": 10,
                    },
                }
            )
            sections[scope].append(
                {
                    "config_id": e8_id,
                    "lane_id": f"e8-e8.v1.d64.b8.q6.r{width}",
                    "metrics": {
                        "bytes_per_code": 101 + width,
                        "recall_at_10": 1.0 if width >= 14 else 0.999,
                        "mse": mse_scale * (17 - width) * 0.9,
                        "zero_miss_queries": 10,
                        "missed_queries": 0,
                        "exact_order_failures": 0,
                        "n_queries": 10,
                        "top1_hits": 10,
                    },
                }
            )
    findings = evidence._build_findings(sections)
    assert set(findings["width_tradeoffs"]) == set(sections)
    for scope in sections:
        for width in evidence.WIDTHS:
            entry = findings["width_tradeoffs"][scope][str(width)]
            assert entry["byte_delta_e8_minus_hp"] == 1
            assert entry["lower_mse"] is True
            assert entry["fewer_exact_order_failures"] is (width < 16)
    assert findings["e8_e8_extra_byte"]["decision"]["real-embeddings-64d"][
        "always_lower_mse"
    ] is True
    assert (
        14
        in findings["e8_e8_extra_byte"]["decision"]["real-embeddings-64d"][
            "fewer_exact_order_failures_widths"
        ]
    )


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_conformance_samples_cover_both_kernels():
    rng = np.random.default_rng(7)
    samples = [
        {
            "corpus": "20newsgroups",
            "vectors": rng.normal(size=(8, 64)),
            "queries": rng.normal(size=(2, 64)),
        },
        {
            "corpus": "sift",
            "vectors": rng.normal(size=(8, 128)),
            "queries": rng.normal(size=(2, 128)),
        },
    ]
    conformance = evidence.run_conformance_samples(
        samples, configs=(evidence.CONFIGS[0], evidence.CONFIGS[1])
    )
    assert conformance["schema"] == "mycelium-high-recall-conformance@1"
    assert conformance["passed"] is True
    assert conformance["checks_total"] == 16
    assert conformance["checks_passed"] == 16
    assert conformance["failures"] == []
    assert conformance["python_node_parity"] is True
    assert conformance["sharded_portable"] is True
    assert conformance["mutations_rejected"] is True
    assert conformance["corpora"] == ["20newsgroups", "sift"]
    assert len(conformance["by_lane"]) == 4
    kernels = {entry["details"]["codec"] for entry in conformance["by_lane"].values()}
    assert kernels == {"packed-residual-e8-hp", "packed-residual-e8-e8"}
    for lane_id, entry in conformance["by_lane"].items():
        assert entry["passed"] is True
        assert all(entry["checks"].values())
        assert entry["details"]["lane_id"] == lane_id
        assert entry["details"]["python"]["reencode_matches_codes"] in (True, False)


def _tiny_corpus(corpus_id: str, dim: int, seed: int):
    rng = np.random.default_rng(seed)
    train = rng.normal(size=(16, dim))
    queries = rng.normal(size=(4, dim))
    fold = _fold_from_arrays(corpus_id, 0, train, queries)
    return {
        "id": corpus_id,
        "description": f"tiny {corpus_id}",
        "dim": dim,
        "full_documents": 20,
        "source_meta": {"source": "test"},
        "corpus_sha256": _sha256_arrays(train, queries),
        "zero_rows_removed": 0,
        "folds": [fold],
    }


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required")
def test_fast_run_writes_receipt_and_report_without_trailing_whitespace(
    tmp_path, monkeypatch
):
    real = [
        _tiny_corpus("20newsgroups", 64, 1),
        _tiny_corpus("digits", 64, 2),
    ]
    sift = _tiny_corpus("sift", 128, 4)
    monkeypatch.setattr(evidence, "_load_real_corpora", lambda fast: real)
    monkeypatch.setattr(
        evidence, "load_sift_corpus", lambda path, fast=False: sift
    )
    out = tmp_path / "evidence.json"
    report = tmp_path / "report.md"
    receipt = evidence.run(
        fast=True,
        out=out,
        report=report,
        command="test-fast",
    )
    assert out.is_file() and report.is_file()
    loaded = json.loads(out.read_text(encoding="utf-8"))
    assert loaded["schema"] == "mycelium-high-recall-lane-evidence@1"
    assert loaded["task_key"] == "T278-CORE-631V2"
    assert loaded["fast"] is True
    assert len(loaded["rows"]) == 12
    assert all(row["opt_in"] is True for row in loaded["rows"])
    assert set(loaded["by_corpus"]) == {
        "20newsgroups",
        "digits",
        "sift",
    }
    assert loaded["conformance"]["passed"] is True
    assert len(loaded["conformance"]["by_lane"]) == 12
    assert loaded["findings"]["e8_e8_extra_byte"]["decision"]
    assert receipt["rows"] == loaded["rows"]
    page = report.read_text(encoding="utf-8")
    assert "## Width guide: 6+10, 6+14, or 6+16" in page
    assert "## Conformance harness" in page
    assert "## Caveats" in page
    assert "tests/test_high_recall_evidence.py" in page
    assert not any(line != line.rstrip() for line in page.splitlines())

    # --render-only accepts a gate without rerunning measurements.
    gate_path = tmp_path / "gate.json"
    gate_path.write_text(
        json.dumps(
            {
                "schema": "mycelium-high-recall-gate@1",
                "default_unchanged": True,
                "binding": False,
                "default_changed": False,
                "candidates": {
                    "e8-hp.v1.d64.b8.q6.r10": {
                        "kernel": "e8-hp",
                        "evidence_ready": True,
                        "recommended_use": "opt_in",
                        "missing_gates": [],
                    }
                },
                "note": "opt-in test gate",
            }
        ),
        encoding="utf-8",
    )
    rendered = tmp_path / "rendered.md"
    assert (
        evidence.main(
            [
                "--render-only",
                "--out",
                str(out),
                "--report",
                str(rendered),
                "--gate",
                str(gate_path),
            ]
        )
        == 0
    )
    gated = rendered.read_text(encoding="utf-8")
    assert "## Promotion gate" in gated
    assert "e8-hp.v1.d64.b8.q6.r10" in gated
    assert not any(line != line.rstrip() for line in gated.splitlines())
