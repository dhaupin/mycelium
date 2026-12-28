import numpy as np
import pytest

from types import SimpleNamespace

from experiments.reliability import run
from mycelium import MyceliumDB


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


def test_soak_resume_continues_the_cumulative_clock(tmp_path):
    from experiments.reliability import _load_state, _soak

    state_path = tmp_path / "soak-state.json"
    latency_path = tmp_path / "soak-latencies.npy"
    first = _soak(
        tmp_path,
        0.3,
        np.random.default_rng(1),
        checkpoint_interval=0.05,
        retain_cycles=5,
        state_path=state_path,
        latency_path=latency_path,
    )
    assert first["complete"] is True
    assert len(first["segments"]) == 1
    assert state_path.exists() and latency_path.exists()

    state = _load_state(state_path)
    second = _soak(
        tmp_path,
        float(first["cumulative_seconds"]) + 0.4,
        np.random.default_rng(1),
        checkpoint_interval=0.05,
        retain_cycles=5,
        state=state,
        state_path=state_path,
        latency_path=latency_path,
    )
    assert second["resumed"] is True
    assert second["cycles"] > first["cycles"]
    assert len(second["segments"]) == 2
    assert second["complete"] is True
    assert second["verify_ok"] is True
    assert second["cumulative_seconds"] > first["cumulative_seconds"]


def test_soak_marks_an_unclean_segment(tmp_path):
    from experiments.reliability import _fresh_state, _soak

    state = _fresh_state(1.5)
    state.update(
        {
            "cycles": 10,
            "operations": 1000,
            "cumulative_seconds": 1.0,
            "last_checkpoint": {
                "at": "2026-01-01T00:00:01Z",
                "cumulative_seconds": 1.0,
                "cycles": 10,
                "operations": 1000,
            },
        }
    )
    soak = _soak(
        tmp_path,
        1.5,
        np.random.default_rng(1),
        state=state,
        retain_cycles=5,
    )
    assert soak["resumed"] is True
    assert soak["segments"][0]["reason"] == "unclean"
    assert soak["segments"][0]["cycles"] == 10
    assert soak["cycles"] > 10
    assert soak["verify_ok"] is True


def test_soak_segment_stop_can_resume(tmp_path):
    from experiments.reliability import _load_state, _soak

    state_path = tmp_path / "soak-state.json"
    latency_path = tmp_path / "soak-latencies.npy"
    first = _soak(
        tmp_path,
        60,
        np.random.default_rng(1),
        segment_seconds=0.2,
        checkpoint_interval=0.05,
        retain_cycles=5,
        state_path=state_path,
        latency_path=latency_path,
    )
    assert first["complete"] is False
    assert first["reason"] == "segment"
    assert not first["errors"]

    state = _load_state(state_path)
    second = _soak(
        tmp_path,
        first["cumulative_seconds"] + 0.4,
        np.random.default_rng(1),
        state=state,
        checkpoint_interval=0.05,
        retain_cycles=5,
        state_path=state_path,
        latency_path=latency_path,
    )
    assert second["resumed"] is True
    assert second["complete"] is True
    assert second["cycles"] > first["cycles"]


def test_soak_retention_bounds_the_key_space(tmp_path):
    from experiments.reliability import _soak

    soak = _soak(
        tmp_path,
        0.3,
        np.random.default_rng(1),
        retain_cycles=5,
        window_seconds=0.1,
    )
    db = MyceliumDB(tmp_path / "soak.npz", dim=16)
    try:
        assert len(db) <= 5 * 20 + 20
    finally:
        db.close()
    assert soak["retain_cycles"] == 5


def test_soak_only_receipt_writes_state(tmp_path):
    result = run(
        SimpleNamespace(
            soak_seconds=0.2,
            seed=5,
            soak_only=True,
            soak_dir=str(tmp_path),
            checkpoint_interval=0.05,
            retain_cycles=5,
            rss_interval=0.05,
            window_seconds=0.1,
            max_rss_mb=0,
        )
    )
    assert result["schema"] == "mycelium-soak@1"
    assert result["summary"]["complete"] is True
    assert result["summary"]["segments"] == 1
    assert result["soak"]["verify_ok"] is True
    assert (tmp_path / "soak-state.json").exists()
    assert (tmp_path / "soak-latencies.npy").exists()


def test_resume_requires_a_soak_dir():
    with pytest.raises(ValueError, match="--resume requires --soak-dir"):
        run(SimpleNamespace(soak_seconds=0, fuzz_iterations=1, seed=5, resume=True))
