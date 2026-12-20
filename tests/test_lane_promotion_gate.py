import json
import sys
from pathlib import Path

from experiments import lane_promotion_gate as gate
from experiments.lane_promotion_gate import (
    CANDIDATE,
    DEFAULT,
    evaluate,
    evaluate_high_recall,
)
from mycelium.store.lane_spec import LaneSpec


def test_evidence_ready_with_maintainer_decision():
    report = evaluate()
    assert report["default"] == DEFAULT
    assert report["candidate"] == CANDIDATE
    assert report["evidence_ready"] is True
    assert report["gates"]["second_corpus"] is True
    assert report["gates"]["node_conformance"] is True
    assert report["gates"]["sharded_portable"] is True
    assert report["gates"]["real_votes"] is False
    assert report["gates"]["maintainer_decision"] is True
    assert report["gates"]["maintainer_signoff"] is True
    assert report["ready_for_binding"] is True
    assert report["binding"] is True
    assert report["default_changed"] is False
    assert report["decision"]["result"] == f"keep-{DEFAULT}"


def _high_recall_evidence() -> dict:
    configs = []
    for kernel, codec, prefix in (
        ("e8-hp", "packed-residual-e8-hp", "hp_scalar"),
        ("e8-e8", "packed-residual-e8-e8", "hp_e8"),
    ):
        for residual in (10, 14, 16):
            spec64 = LaneSpec(kernel, 64, 6, residual)
            configs.append(
                {
                    "id": f"{prefix}_b6_r{residual}",
                    "lane_id": spec64.lane_id(),
                    "kernel": kernel,
                    "codec": codec,
                    "base_bits": 6,
                    "residual_bits": residual,
                }
            )
    rows = []
    for config in configs:
        spec64 = LaneSpec.from_lane_id(config["lane_id"])
        spec128 = LaneSpec(
            config["kernel"], 128, 6, config["residual_bits"]
        )
        rows.append(
            {
                "lane_id": spec64.lane_id(),
                "spec": spec64.to_dict(),
                "opt_in": True,
                "corpus": "real-embeddings-64d",
                "metrics": {
                    "bytes_per_code": spec64.make_codec().nbytes,
                    "recall_at_10": 1.0,
                    "mse": 1e-10,
                },
            }
        )
        rows.append(
            {
                "lane_id": spec128.lane_id(),
                "spec": spec128.to_dict(),
                "opt_in": True,
                "corpus": "sift1m-subset-128d",
                "metrics": {
                    "bytes_per_code": spec128.make_codec().nbytes,
                    "recall_at_10": 1.0,
                    "mse": 1e-10,
                },
            }
        )
    by_corpus = {}
    for corpus in ("20newsgroups", "digits", "repo-text"):
        by_corpus[corpus] = {}
        for config in configs:
            spec64 = LaneSpec.from_lane_id(config["lane_id"])
            by_corpus[corpus][config["id"]] = {
                "config_id": config["id"],
                "lane_id": config["lane_id"],
                "bytes_per_vector": spec64.make_codec().nbytes,
                "n_queries": 300,
                "recall_at_10": 1.0,
                "mean_mse": 1e-10,
                "missed_queries": 0,
                "zero_miss_queries": 300,
                "exact_order_failures": 0,
                "top1_hits": 300,
                "folds": 3,
                "status": "ok",
            }
    by_corpus["sift"] = {}
    for config in configs:
        spec128 = LaneSpec(config["kernel"], 128, 6, config["residual_bits"])
        by_corpus["sift"][config["id"]] = {
            "config_id": config["id"],
            "lane_id": config["lane_id"],
            "bytes_per_vector": spec128.make_codec().nbytes,
            "n_queries": 150,
            "recall_at_10": 1.0,
            "mean_mse": 1e-10,
            "missed_queries": 0,
            "zero_miss_queries": 150,
            "exact_order_failures": 0,
            "top1_hits": 150,
            "folds": 3,
            "status": "ok",
        }
    return {
        "schema": "mycelium-high-recall-lane-evidence@1",
        "task_key": "T278-CORE-631V2",
        "configs": configs,
        "rows": rows,
        "by_corpus": by_corpus,
        "corpora": {
            "20newsgroups": {"source": "20newsgroups-lsa", "dim": 64},
            "digits": {"source": "sklearn-digits", "dim": 64},
            "repo-text": {
                "source": "repository-markdown-tfidf-svd64",
                "dim": 64,
            },
            "sift": {
                "source": "ann-benchmarks-sift1m-hdf5",
                "dim": 128,
                "train_rows": 1_000_000,
                "queries": 10_000,
            },
        },
        "conformance": {
            "schema": "mycelium-high-recall-conformance@1",
            "passed": True,
            "checks_total": 12,
            "checks_passed": 12,
            "failures": [],
            "python_node_parity": True,
            "sharded_portable": True,
            "mutations_rejected": True,
            "corpora": ["20newsgroups", "sift"],
            "by_lane": {
                config["lane_id"]: {
                    "passed": True,
                    "checks": {
                        "python_roundtrip": True,
                        "node_parity": True,
                        "sharded_portable": True,
                        "mutations_rejected": True,
                    },
                    "details": {},
                }
                for config in configs
            },
        },
    }


def _write_evidence(tmp_path: Path, evidence: dict | None = None) -> Path:
    path = tmp_path / "evidence.json"
    path.write_text(
        json.dumps(evidence or _high_recall_evidence(), indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def test_high_recall_gate_clears_all_evidence_gates(tmp_path):
    path = _write_evidence(tmp_path)
    report = evaluate_high_recall(evidence_path=path)
    assert report["schema"] == "mycelium-high-recall-gate@1"
    assert report["task_key"] == "T278-CORE-631V2"
    assert report["default"] == DEFAULT
    assert report["default_unchanged"] is True
    assert report["binding"] is False
    assert report["default_changed"] is False
    assert report["all_evidence_ready"] is True
    assert len(report["candidates"]) == 6
    assert all(report["gates"].values())
    for lane_id, candidate in report["candidates"].items():
        assert candidate["lane_id"] == lane_id
        assert candidate["evidence_ready"] is True
        assert candidate["ready_for_binding"] is False
        assert candidate["default_change_requested"] is False
        assert candidate["recommendation"] == "opt_in"
        assert candidate["missing_gates"] == []
        assert all(candidate["gates"].values())
    hp10 = report["candidates"]["e8-hp.v1.d64.b8.q6.r10"]
    assert hp10["bytes_per_vector_dim64"] == 133


def test_high_recall_gate_detects_missing_sift_row(tmp_path):
    evidence = _high_recall_evidence()
    evidence["by_corpus"]["sift"].pop("hp_scalar_b6_r10")
    path = _write_evidence(tmp_path, evidence)
    report = evaluate_high_recall(evidence_path=path)
    candidate = report["candidates"]["e8-hp.v1.d64.b8.q6.r10"]
    assert candidate["gates"]["sift_corpus"] is False
    assert candidate["missing_gates"] == ["sift_corpus"]
    assert candidate["evidence_ready"] is False
    assert candidate["recommendation"] == "hold"
    assert report["gates"]["sift_corpus"] is False
    assert report["all_evidence_ready"] is False


def test_high_recall_gate_detects_missing_node_conformance(tmp_path):
    evidence = _high_recall_evidence()
    lane_id = "e8-e8.v1.d64.b8.q6.r14"
    evidence["conformance"]["by_lane"][lane_id]["checks"]["node_parity"] = False
    path = _write_evidence(tmp_path, evidence)
    report = evaluate_high_recall(evidence_path=path)
    candidate = report["candidates"][lane_id]
    assert candidate["gates"]["python_conformance"] is True
    assert candidate["gates"]["node_conformance"] is False
    assert candidate["missing_gates"] == ["node_conformance"]
    assert candidate["evidence_ready"] is False
    assert report["gates"]["node_conformance"] is False


def test_high_recall_gate_detects_missing_opt_in_row(tmp_path):
    evidence = _high_recall_evidence()
    lane_id = "e8-hp.v1.d64.b8.q6.r16"
    evidence["rows"] = [
        row
        for row in evidence["rows"]
        if not (row["lane_id"] == lane_id and row.get("opt_in") is True)
    ]
    path = _write_evidence(tmp_path, evidence)
    report = evaluate_high_recall(evidence_path=path)
    candidate = report["candidates"][lane_id]
    assert candidate["gates"]["opt_in_only"] is False
    assert candidate["missing_gates"] == ["opt_in_only"]
    assert candidate["evidence_ready"] is False


def test_high_recall_gate_fails_safely_when_default_lane_moves(tmp_path):
    root = tmp_path / "root"
    (root / "docs").mkdir(parents=True)
    (root / "docs" / "MIGRATION.md").write_text(
        "Migration remains not authorized.\n", encoding="utf-8"
    )
    (root / "labs" / "data").mkdir(parents=True)
    (root / "labs" / "data" / "lane_default.json").write_text(
        json.dumps(
            {
                "schema": "mycelium-lane-default@1",
                "codec": "packed-residual-e8",
                "base_bits": 6,
                "residual_bits": 7,
                "example_lane_id": "e8.v1.d64.b8.q6.r7",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    path = _write_evidence(tmp_path)
    report = evaluate_high_recall(root=root, evidence_path=path)
    assert report["default_unchanged"] is False
    assert report["gates"]["default_unchanged"] is False
    assert report["all_evidence_ready"] is False
    for candidate in report["candidates"].values():
        assert candidate["gates"]["default_unchanged"] is False
        assert candidate["gates"]["migration_note"] is True
        assert "default_unchanged" in candidate["missing_gates"]
        assert candidate["recommendation"] == "hold"


def test_high_recall_gate_cli_writes_requested_output(tmp_path, monkeypatch, capsys):
    path = _write_evidence(tmp_path)
    output = tmp_path / "gate.json"
    default_gate = gate.OUT
    before = default_gate.read_bytes() if default_gate.exists() else None
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "lane_promotion_gate",
            "--high-recall",
            "--evidence",
            str(path),
            "--out",
            str(output),
        ],
    )
    gate.main()
    capsys.readouterr()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["schema"] == "mycelium-high-recall-gate@1"
    assert report["all_evidence_ready"] is True
    after = default_gate.read_bytes() if default_gate.exists() else None
    assert after == before
