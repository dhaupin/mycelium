from types import SimpleNamespace

from experiments.reliability import run


def test_bounded_reliability_slice_passes():
    result = run(
        SimpleNamespace(soak_seconds=0, fuzz_iterations=10, seed=5)
    )

    assert result["summary"]["failed"] == 0
    assert result["summary"]["failed_names"] == []
    assert result["summary"]["fuzz_non_value_errors"] == 0
    assert result["summary"]["soak_errors"] == 0
    assert result["soak"]["verify_ok"] is True
    assert all(row["status"] == "pass" for row in result["scenarios"])
