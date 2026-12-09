"""T54 storage succession proof tests."""

from __future__ import annotations

import json

import numpy as np
import pytest

from experiments.succession_proof import D4, E8, EXACT, make_corpus, run_succession_proof
from mycelium.db import MyceliumDB
from mycelium.store.succession import (
    Generation,
    SuccessionPolicy,
    choose_least_volatile,
    export_portable,
    recall_at_k,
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


def test_empty_exact_generation_is_valid(tmp_path):
    path = write_generation(
        tmp_path / "empty.myc", EXACT, [], np.empty((0, 64), dtype=np.float32), []
    )
    evidence = verify_generation(path, EXACT, [], np.empty((0, 64)), [])
    assert evidence.count == 0
    assert evidence.vector_mse == 0.0
    assert evidence.recall_at_k == 1.0


def test_recall_treats_distance_ties_as_correct(tmp_path):
    vectors = np.tile(np.arange(8, dtype=np.float32), (4, 1))
    keys = ["a", "b", "c", "d"]
    payloads = [{"id": key} for key in keys]
    path = write_generation(tmp_path / "ties.myc", EXACT, keys, vectors, payloads)
    evidence = verify_generation(path, EXACT, keys, vectors, payloads, queries=vectors[:1], k=1)
    assert evidence.recall_at_k == 1.0


def test_portable_rejects_trailing_bytes(tmp_path):
    keys = ["a", "b"]
    vectors = np.asarray([[0.0] * 64, [1.0] * 64], dtype=np.float32)
    payloads = [{"id": "a"}, {"id": "b"}]
    path = write_generation(tmp_path / "e8.myc", E8, keys, vectors, payloads)
    portable = tmp_path / "e8.mycs"
    export_portable(path, E8, portable, 64)
    portable.write_bytes(portable.read_bytes() + b"JUNK")
    with pytest.raises(ValueError, match="trailing bytes"):
        MyceliumDB.open_portable(portable)


def test_recall_at_k_public_helper_counts_ties_and_distinct_misses():
    keys = ["a", "b", "c", "d"]
    query = np.asarray([[0.5, 0.0]], dtype=np.float32)

    tied = np.asarray([[0.0, 0.0], [1.0, 0.0], [2.0, 0.0], [3.0, 0.0]], dtype=np.float32)
    target = {key: (tied[index], {"id": key}) for index, key in enumerate(keys)}
    assert recall_at_k(target, tied, keys, query, k=1) == 1.0

    moved = dict(target)
    moved["a"] = (np.asarray([9.0, 9.0], dtype=np.float32), {"id": "a"})
    # b is still inside the tied threshold, so the answer remains correct.
    assert recall_at_k(moved, tied, keys, query, k=1) == 1.0

    distinct = np.asarray([[0.0, 0.0], [10.0, 0.0], [20.0, 0.0], [30.0, 0.0]], dtype=np.float32)
    moved = {key: (distinct[index], {"id": key}) for index, key in enumerate(keys)}
    moved["a"] = (np.asarray([9.0, 9.0], dtype=np.float32), {"id": "a"})
    assert recall_at_k(moved, distinct, keys, np.asarray([[0.0, 0.0]], dtype=np.float32), k=1) == 0.0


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
