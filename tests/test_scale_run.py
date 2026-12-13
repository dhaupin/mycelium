"""S1: the harness must measure against exact ground truth."""

from __future__ import annotations

import json
from argparse import Namespace
from pathlib import Path

import numpy as np

from experiments.scale_contract import validate_result
from experiments.scale_run import exact_top_k, main, run


def test_exact_top_k_matches_brute_force():
    rng = np.random.default_rng(3)
    base = rng.normal(size=(137, 9)).astype(np.float32)
    query = rng.normal(size=(11, 9)).astype(np.float32)
    got = exact_top_k(base, query, 5, chunk=17)
    expected = np.argsort(
        ((query[:, None, :] - base[None, :, :]) ** 2).sum(axis=2), axis=1
    )[:, :5]
    assert np.array_equal(got, expected)


def test_a_small_synthetic_run_is_reproducible_and_valid(tmp_path):
    args = Namespace(
        corpus="synthetic",
        data_dir=str(tmp_path),
        count=300,
        dim=8,
        queries=5,
        k=10,
        seed=7,
        index="flat",
        nprobe=None,
        batch=100,
        exact_chunk=64,
        compact=False,
        path=str(tmp_path / "db.npz"),
        disk="test",
        out=str(tmp_path / "run.json"),
    )
    first = run(args)
    second = run(args)
    assert validate_result(first)["metrics"]["recall_at_10"] == 1.0
    assert first["metrics"]["recall_at_10"] == second["metrics"]["recall_at_10"]
    assert first["corpus"]["seed"] == 7
    assert first["corpus"]["count"] == 300


def test_the_cli_writes_a_valid_result(tmp_path):
    out = tmp_path / "run.json"
    code = main(
        [
            "--corpus",
            "synthetic",
            "--count",
            "200",
            "--dim",
            "8",
            "--queries",
            "4",
            "--path",
            str(tmp_path / "db.npz"),
            "--out",
            str(out),
        ]
    )
    assert code == 0
    data = json.loads(Path(out).read_text(encoding="utf-8"))
    assert validate_result(data)["schema"] == "mycelium-scale-run@1"


def _write_fvecs(path, array):
    width = np.int32(array.shape[1])
    with path.open("wb") as handle:
        for row in array.astype(np.float32):
            handle.write(width.tobytes())
            handle.write(row.tobytes())


def test_sift_subset_recomputes_truth_and_names_the_subset(tmp_path):
    rng = np.random.default_rng(11)
    base = rng.normal(size=(20, 8)).astype(np.float32)
    query = rng.normal(size=(4, 8)).astype(np.float32)
    _write_fvecs(tmp_path / "sift_base.fvecs", base)
    _write_fvecs(tmp_path / "sift_query.fvecs", query)
    args = Namespace(
        corpus="sift1m",
        data_dir=str(tmp_path),
        limit=7,
        count=100000,
        dim=64,
        queries=4,
        k=3,
        seed=7,
        index="flat",
        nprobe=None,
        batch=100,
        exact_chunk=64,
        compact=False,
        path=str(tmp_path / "db.npz"),
        disk="test",
        out=str(tmp_path / "run.json"),
    )
    result = run(args)
    assert result["corpus"]["name"] == "sift1m-subset"
    assert result["corpus"]["count"] == 7
    assert result["corpus"]["subset"] is True
    assert result["metrics"]["recall_at_10"] == 1.0
