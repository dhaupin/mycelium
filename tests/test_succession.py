"""T54 storage succession proof tests."""

from __future__ import annotations

import json

import pytest

from experiments.succession_proof import D4, E8, EXACT, make_corpus, run_succession_proof
from mycelium.store.succession import (
    Generation,
    SuccessionPolicy,
    choose_least_volatile,
    verify_generation,
    write_generation,
)


def test_generation_changes_are_explicit():
    assert EXACT.changes(E8) == ("compact",)
    assert EXACT.changes(D4) == ("compact", "codec")
    assert Generation("exact-flat").changes(EXACT) == ()


def test_least_volatile_prefers_the_smallest_change_that_clears_the_budget():
    policy = SuccessionPolicy(max_mse=0.5, min_recall=0.9, max_changes=2)
    exact = EXACT
    one_change = E8
    two_changes = D4
    evidence = {
        "e8-6-5": type(
            "Evidence",
            (),
            {"vector_mse": 0.001, "recall_at_k": 0.99, "bytes": 100},
        )(),
        "d4-6": type(
            "Evidence",
            (),
            {"vector_mse": 0.0001, "recall_at_k": 0.99, "bytes": 50},
        )(),
    }
    selected = choose_least_volatile(exact, [two_changes, one_change], evidence, policy)
    assert selected.name == "e8-6-5"


def test_verify_generation_rejects_a_wrong_metadata_label(tmp_path):
    keys, vectors, payloads, _ = make_corpus(count=8, dim=64, seed=3)
    path = write_generation(tmp_path / "exact.myc", EXACT, keys, vectors, payloads)
    with pytest.raises(AssertionError, match="generation metadata mismatch"):
        verify_generation(path, E8, keys, vectors, payloads)


def test_succession_proof_covers_migration_rollback_and_tamper(tmp_path):
    report = run_succession_proof(tmp_path / "succession", count=64, dim=64, seed=7)
    assert report["status"] == "proven", report["checks"]
    assert all(check["ok"] for check in report["checks"])
    names = {item["generation"] for item in report["generations"]}
    assert {"exact-flat", "d4-6", "e8-6-5", "e8-6-5-chained", "e8-4-shard", "portable-e8"} <= names
    assert report["dynamic"]["count"] == 72
    assert report["policy"]["selected"] == "e8-6-5"
    json.dumps(report, sort_keys=True)
