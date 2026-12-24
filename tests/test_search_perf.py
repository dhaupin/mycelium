import json
from argparse import Namespace
from pathlib import Path

from experiments.search_perf import (
    PROVENANCE_SCHEMA,
    PROVENANCE_SOURCES,
    build_matrix,
    choose_plan,
    load_pinned_plan,
    normalized_config,
    plans_match,
    run,
    source_fingerprint,
)

ROOT = Path(__file__).resolve().parent.parent


def _receipt(plan):
    return {
        "schema": "mycelium-search-perf@1",
        "corpus": {"name": "synthetic", "dim": 8, "count": 256},
        "chosen": {"plan": plan},
    }


def test_matrix_is_deterministic_and_has_fixed_and_adaptive_plans():
    first = build_matrix(quick=True)
    second = build_matrix(quick=True)

    assert first == second
    assert any(plan["kind"] == "fixed" for plan in first)
    assert any(plan["kind"] == "adaptive" for plan in first)
    assert len({tuple(sorted(plan.items())) for plan in first}) == len(first)


def test_choose_plan_returns_none_when_no_row_meets_the_target():
    rows = [
        {
            "plan": {"kind": "fixed", "nprobe": 1, "candidates": 10},
            "recall_at_10": 0.9,
            "p50_ms": 1.0,
            "p99_ms": 2.0,
        }
    ]

    assert choose_plan(rows, recall_target=0.95) is None
    assert choose_plan(rows, recall_target=0.9)["plan"]["nprobe"] == 1


def test_load_pinned_plan_reads_and_normalizes_the_baseline(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(
        json.dumps(
            _receipt(
                {
                    "kind": "fixed",
                    "nprobe": 2,
                    "candidates": 50,
                    "adaptive_nprobe": 1.5,
                    "adaptive_extra": 2,
                }
            )
        ),
        encoding="utf-8",
    )
    plan = load_pinned_plan(path)
    assert plan == {
        "kind": "fixed",
        "nprobe": 2,
        "candidates": 50,
        "adaptive_nprobe": None,
        "adaptive_extra": 0,
    }
    assert plans_match(plan, {"kind": "fixed", "nprobe": 2, "candidates": 50})


def test_load_pinned_plan_fails_closed_on_bad_receipts(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"schema": "other"}), encoding="utf-8")
    try:
        load_pinned_plan(path)
    except ValueError as error:
        assert "schema" in str(error)
    else:  # pragma: no cover - guard
        raise AssertionError("bad schema was accepted")


def _args(tmp_path, **extra):
    values = dict(
        corpus="synthetic",
        count=256,
        dim=8,
        queries=8,
        clusters=4,
        noise=0.35,
        seed=7,
        k=5,
        nlist=4,
        batch=64,
        data_dir=None,
        limit=0,
        matrix="quick",
        path=tmp_path / "search-perf.npz",
    )
    values.update(extra)
    return Namespace(**values)


def test_source_fingerprint_is_sorted_and_tracks_content(tmp_path):
    for relative in PROVENANCE_SOURCES:
        destination = tmp_path / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(f"content for {relative}\n", encoding="utf-8")
    first = source_fingerprint(tmp_path)
    assert set(first["files"]) == set(PROVENANCE_SOURCES)
    assert list(first["files"]) == sorted(PROVENANCE_SOURCES)
    assert len(first["sha256"]) == 64
    assert first["files"]["experiments/search_perf.py"]

    changed = tmp_path / "mycelium/store/ivf.py"
    changed.write_text("changed\n", encoding="utf-8")
    second = source_fingerprint(tmp_path)
    assert second["sha256"] != first["sha256"]
    assert second["files"]["mycelium/store/ivf.py"] != first["files"]["mycelium/store/ivf.py"]


def test_run_writes_a_small_reproducible_receipt(tmp_path):
    receipt = run(_args(tmp_path))

    assert receipt["schema"] == "mycelium-search-perf@1"
    assert receipt["index"] == "e8ivf"
    assert receipt["corpus"]["count"] == 256
    assert receipt["corpus"]["queries"] == 8
    assert len(receipt["rows"]) == len(build_matrix(quick=True))
    assert all(0.0 <= row["recall_at_10"] <= 1.0 for row in receipt["rows"])
    assert all(row["p99_ms"] >= 0 for row in receipt["rows"])
    assert receipt["config"]["pinned_plan"] is None

    provenance = receipt["provenance"]
    assert provenance["schema"] == PROVENANCE_SCHEMA
    assert provenance["harness_version"] == receipt["harness_version"]
    assert provenance["corpus_hash"] == receipt["corpus"]["hash"]
    assert provenance["config"] == normalized_config(
        receipt["corpus"], receipt["config"], runtime=receipt["runtime"]
    )
    assert isinstance(provenance["git_dirty"], bool)
    assert provenance["git_commit"] == "unknown" or len(provenance["git_commit"]) == 40
    assert set(provenance["source"]["files"]) == set(PROVENANCE_SOURCES)
    assert len(provenance["source"]["sha256"]) == 64
    assert provenance["source"]["schema"] == "mycelium-search-perf-source@1"


def test_run_measures_a_pinned_plan_even_when_the_matrix_omits_it(tmp_path):
    pinned = {
        "kind": "fixed",
        "nprobe": 3,
        "candidates": 50,
        "adaptive_nprobe": None,
        "adaptive_extra": 0,
    }
    receipt = run(_args(tmp_path, pinned_plan=pinned))

    assert len(receipt["rows"]) == len(build_matrix(quick=True)) + 1
    assert any(plans_match(row["plan"], pinned) for row in receipt["rows"])
    assert receipt["config"]["pinned_plan"] == pinned
    assert receipt["provenance"]["config"] == normalized_config(
        receipt["corpus"], receipt["config"], runtime=receipt["runtime"]
    )
