from argparse import Namespace

from experiments.search_perf import build_matrix, choose_plan, run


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


def test_run_writes_a_small_reproducible_receipt(tmp_path):
    args = Namespace(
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

    receipt = run(args)

    assert receipt["schema"] == "mycelium-search-perf@1"
    assert receipt["index"] == "e8ivf"
    assert receipt["corpus"]["count"] == 256
    assert receipt["corpus"]["queries"] == 8
    assert len(receipt["rows"]) == len(build_matrix(quick=True))
    assert all(0.0 <= row["recall_at_10"] <= 1.0 for row in receipt["rows"])
    assert all(row["p99_ms"] >= 0 for row in receipt["rows"])
