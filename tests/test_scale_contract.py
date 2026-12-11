"""S0: scale runs are validated before they can become a claim."""

from __future__ import annotations

import copy

import pytest

from experiments.scale_contract import (
    ContractError,
    load_manifest,
    validate_result,
)


def sample() -> dict:
    return {
        "schema": "mycelium-scale-run@1",
        "code_version": "0.1.0+abc123",
        "corpus": {
            "name": "synthetic-gaussian",
            "dim": 64,
            "count": 100,
            "synthetic": True,
            "seed": 7,
        },
        "lane": "flat.e8",
        "index": "flat",
        "hardware": {"cpu": "test", "cores": 4, "ram_gb": 16},
        "runtime": {"python": "3.13", "native": False, "node": None},
        "metrics": {
            "recall_at_10": 1.0,
            "qps": 100.0,
            "p50_ms": 1.0,
            "p95_ms": 2.0,
            "p99_ms": 3.0,
            "rss_mb": 50.0,
            "build_s": 0.1,
            "index_bytes": 1000,
            "bytes_per_query": 640.0,
        },
        "config": {"nprobe": None},
        "failures": [],
    }


def test_a_complete_run_validates():
    assert validate_result(sample())["schema"] == "mycelium-scale-run@1"


def test_a_missing_field_is_named():
    data = sample()
    del data["metrics"]["p99_ms"]
    with pytest.raises(ContractError, match="metrics missing p99_ms"):
        validate_result(data)


def test_impossible_recall_is_refused():
    data = sample()
    data["metrics"]["recall_at_10"] = 1.1
    with pytest.raises(ContractError, match="recall_at_10"):
        validate_result(data)


def test_latency_percentiles_must_be_ordered():
    data = sample()
    data["metrics"]["p99_ms"] = 0.5
    with pytest.raises(ContractError, match="p50 <= p95 <= p99"):
        validate_result(data)


def test_a_real_corpus_needs_a_hash():
    data = sample()
    data["corpus"] = {"name": "sift1m", "dim": 128, "count": 1000000}
    with pytest.raises(ContractError, match="needs sha256"):
        validate_result(data)


def test_a_failure_must_be_recorded_with_a_code():
    data = sample()
    data["failures"] = [{"stage": "search"}]
    with pytest.raises(ContractError, match="failures\\[0\\]\\.code"):
        validate_result(data)


def test_the_manifest_has_the_required_corpora_and_no_duplicates():
    manifest = load_manifest()
    names = [entry["name"] for entry in manifest["corpora"]]
    assert len(names) == len(set(names))
    for required in ("sift1m", "gist1m", "20news-lsa64", "digits64", "synthetic-gaussian"):
        assert required in names
    for entry in manifest["corpora"]:
        assert entry["source"]
        assert entry["license"]
        assert entry["status"] in {"not-fetched", "generated", "ready"}


def test_the_validator_refuses_a_duplicate_corpus(tmp_path):
    import json

    manifest = load_manifest()
    data = copy.deepcopy(manifest)
    data["corpora"].append(copy.deepcopy(data["corpora"][0]))
    path = tmp_path / "corpora.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ContractError, match="duplicate corpus"):
        load_manifest(path)
