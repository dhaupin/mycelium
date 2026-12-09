"""T54 storage succession proof tests."""

from __future__ import annotations

import json

import numpy as np
import pytest

from experiments.succession_proof import D4, E8, EXACT, run_succession_proof
from mycelium.store.succession import (
    Generation,
    SuccessionPolicy,
    choose_least_volatile,
    recall_at_k,
)


def test_recall_at_k_uses_one_tie_break_for_both_rankings():
    vectors = np.asarray([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]], dtype=np.float32)
    keys = ["a", "b", "c", "d"]
    queries = np.asarray([[0.5, 0.0]], dtype=np.float32)
    target = {key: (vectors[index], {"id": key}) for index, key in enumerate(keys)}

    # The nearest two vectors tie exactly; an unchanged corpus must still score 1.0.
    assert recall_at_k(target, vectors, keys, queries, k=1) == 1.0

    moved = dict(target)
    moved["a"] = (np.asarray([9.0, 9.0], dtype=np.float32), {"id": "a"})
    assert recall_at_k(moved, vectors, keys, queries, k=1) == 0.0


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


def test_succession_proof_covers_migration_rollback_and_tamper(tmp_path):
    report = run_succession_proof(tmp_path / "succession", count=64, dim=64, seed=7)
    assert report["status"] == "proven", report["checks"]
    assert all(check["ok"] for check in report["checks"])
    names = {item["generation"] for item in report["generations"]}
    assert {"exact-flat", "d4-6", "e8-6-5", "e8-6-5-chained", "e8-4-shard", "portable-e8"} <= names
    assert report["dynamic"]["count"] == 72
    assert report["policy"]["selected"] == "e8-6-5"
    json.dumps(report, sort_keys=True)


def test_succession_real_runs_on_bundled_digits(tmp_path):
    pytest.importorskip("sklearn")
    from experiments.succession_real import run_succession_real

    report = run_succession_real(tmp_path / "real", datasets=["digits"], digits_count=200)
    assert report["status"] == "proven", report["datasets"][0]["checks"]
    dataset = report["datasets"][0]
    assert dataset["counts"]["corpus"] == 200
    assert dataset["policy"]["selected"] == "e8-6-5"
    names = {item["generation"] for item in dataset["generations"]}
    assert {
        "exact-flat",
        "d4-6",
        "e8-6-5",
        "e8-6-5-chained",
        "e8-4-shard",
        "portable-e8",
        "portable-e8-sharded",
    } <= names
    assert all(check["ok"] for check in dataset["checks"])
    assert dataset["rollback"]["vector_mse"] == 0.0
    json.dumps(report, sort_keys=True)
