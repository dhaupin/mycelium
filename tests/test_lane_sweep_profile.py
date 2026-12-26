"""Tests for sweeps on named profiles.

A profile sweep must use the profile's train split and held-out queries, record
the profile name and pinned hash, and refuse options that would change the
corpus under a pinned name.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(args):
    return subprocess.run(
        [sys.executable, "-m", "experiments.lane_sweep", *args],
        cwd=ROOT,
        env=dict(os.environ, PYTHONPATH=str(ROOT)),
        capture_output=True,
        text=True,
    )


def test_profile_sweep_uses_named_corpus_and_queries(tmp_path):
    out = tmp_path / "report.json"
    scores = tmp_path / "scores.jsonl"
    proc = _run(
        [
            "--profile",
            "fixed-64",
            "--force",
            "--timing-free",
            "--out",
            str(out),
            "--scores-out",
            str(scores),
        ]
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(out.read_text())
    corpus = report["corpus"]
    assert corpus["profile"] == "fixed-64"
    assert corpus["hash"] == "b21f3db7fd2472320221d8d6a4c3f23ad04452ea5767e421c598cdd526b582b1"
    assert corpus["samples"] == 128
    assert corpus["queries"] == 32
    assert corpus["self_queries"] is False
    row = report["pareto"][0]
    assert row["metrics"]["query_count"] == 32
    assert 0.0 <= row["metrics"]["recall_at_10"] <= 1.0


def test_profile_sweep_rejects_outlier_options(tmp_path):
    proc = _run(
        [
            "--profile",
            "fixed-64",
            "--outlier-dims",
            "1",
            "--out",
            str(tmp_path / "report.json"),
            "--scores-out",
            str(tmp_path / "scores.jsonl"),
        ]
    )
    assert proc.returncode == 2
    assert "outlier" in proc.stderr
