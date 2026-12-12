import numpy as np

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


def test_soak_records_rss_samples_and_windows(tmp_path):
    from experiments.reliability import _soak

    soak = _soak(
        tmp_path,
        0.3,
        np.random.default_rng(1),
        rss_interval=0.05,
        window_seconds=0.1,
    )
    assert len(soak["rss_samples"]) >= 2
    assert soak["windows"]
    assert soak["rss_growth_mb"] == round(
        soak["rss_end_mb"] - soak["rss_start_mb"], 1
    )
    assert soak["verify_ok"] is True


def test_soak_stops_at_the_rss_budget(tmp_path):
    from experiments.reliability import _soak

    soak = _soak(tmp_path, 60, np.random.default_rng(1), max_rss_mb=1.0)
    assert soak["rss_budget_exceeded"] is True
    assert soak["errors"]
