"""The community audit wrapper stays explicit and keeps state out of /tmp."""

from __future__ import annotations

import importlib.util
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "mycelium_ops_audit", ROOT / "scripts" / "ops" / "audit.py"
)
audit = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(audit)


def test_host_record_has_reproducibility_fields(tmp_path):
    record = audit.host_record(tmp_path)
    assert record["python"]
    assert record["machine"]
    assert record["cpu_count"] >= 1
    assert "git_sha" in record
    assert record["native"]


def test_sift100k_profile_records_the_subset(tmp_path):
    args = Namespace(
        profile="sift100k",
        data_dir=str(tmp_path / "sift.hdf5"),
        queries=None,
        max_rss_mb=0,
        disk="test",
    )
    command = audit._scale_command(
        args, tmp_path / "out.json", tmp_path / "db.npz"
    )
    assert command[:3] == [audit.sys.executable, "-m", "experiments.scale_run"]
    assert command[command.index("--limit") + 1] == "100000"
    assert "--compact" in command
    assert "--warm-index" in command


def test_soak_24h_defaults_are_bounded(tmp_path):
    args = Namespace(
        level="24h",
        soak_seconds=None,
        soak_dir=None,
        resume=True,
        segment_seconds=0.0,
        seed=5,
        rss_interval=30.0,
        window_seconds=3600.0,
        checkpoint_interval=60.0,
        retain_cycles=None,
        max_rss_mb=0.0,
        work_dir=str(tmp_path),
    )
    command, seconds, soak_dir = audit._soak_command(args, tmp_path / "out.json")
    assert seconds == 86400.0
    assert soak_dir == tmp_path / "soak"
    assert command[command.index("--retain-cycles") + 1] == "100"
    assert "--resume" in command


def test_dry_run_does_not_invoke_a_runner(tmp_path):
    code = audit.main(
        [
            "--work-dir",
            str(tmp_path),
            "scale",
            "--profile",
            "synthetic100k",
            "--dry-run",
        ]
    )
    assert code == 0
    assert not (tmp_path / "receipts" / "scale-synthetic100k.json").exists()


def test_lane_solver_is_opt_in_and_estimates_throughput(tmp_path):
    code = audit.main(
        [
            "--work-dir",
            str(tmp_path),
            "solve",
            "--jobs",
            "2",
            "--dry-run",
        ]
    )
    assert code == 0
    assert not list((tmp_path / "solves").glob("solve-*.json"))
