"""Streaming scale runner: chunk stability, shard build, and failure receipt."""

import json
from argparse import Namespace

import numpy as np
import pytest

from experiments.scale_contract import validate_result
from experiments.scale_run import exact_top_k
from experiments import stream_scale
from experiments.stream_scale import (
    _synthetic_chunks,
    exact_top_k_stream,
    run,
    search_shards,
)
from mycelium.store.sharding import ShardedDB


def _args(tmp_path, **overrides):
    values = {
        "corpus": "synthetic",
        "data_dir": str(tmp_path / "missing.h5"),
        "count": 400,
        "dim": 8,
        "queries": 5,
        "k": 10,
        "seed": 7,
        "shards": 4,
        "index": "flat",
        "nprobe": None,
        "batch": 50,
        "exact_chunk": 64,
        "compact": True,
        "warm_index": True,
        "max_rss_mb": 0.0,
        "resume": False,
        "isolate_shards": False,
        "workers": 1,
        "root": str(tmp_path / "shards"),
        "out": str(tmp_path / "out.json"),
    }
    values.update(overrides)
    return Namespace(**values)


def _write_hdf5(path, train, test, neighbors=None):
    # Optional HDF5 helpers need h5py; skip the calling test when h5py is absent.
    h5py = pytest.importorskip("h5py")
    with h5py.File(path, "w") as handle:
        handle.create_dataset("train", data=train)
        handle.create_dataset("test", data=test)
        if neighbors is not None:
            handle.create_dataset("neighbors", data=neighbors)


def _chunk_rows(count, dim, batch, seed):
    rows = {}
    for start, block in _synthetic_chunks(count, dim, batch, seed):
        for offset, row in enumerate(block):
            rows[start + offset] = row
    return rows


def test_synthetic_chunks_do_not_depend_on_batch_size():
    small = _chunk_rows(300, 8, 7, 11)
    large = _chunk_rows(300, 8, 64, 11)
    assert small.keys() == large.keys()
    for index in small:
        assert np.array_equal(small[index], large[index])


def test_exact_top_k_stream_matches_the_in_memory_result():
    rng = np.random.default_rng(3)
    base = rng.normal(size=(500, 8)).astype(np.float32)
    query = rng.normal(size=(6, 8)).astype(np.float32)
    expected = exact_top_k(base, query, 10, chunk=64)
    found = exact_top_k_stream(
        lambda: ((start, base[start : start + 64]) for start in range(0, len(base), 64)),
        query,
        10,
    )
    assert np.array_equal(found, expected)


def test_streaming_build_is_a_valid_sharded_database(tmp_path):
    args = _args(tmp_path)
    receipt = run(args)
    assert receipt["failures"] == []
    assert receipt["schema"] == "mycelium-scale-run@1"
    assert receipt["metrics"]["recall_at_10"] == 1.0
    assert sum(entry["count"] for entry in receipt["shards"]) == 400
    assert len(receipt["shards"]) == 4
    validate_result(receipt)

    database = ShardedDB(args.root, readonly=True)
    assert database.stats()["count"] == 400
    assert database.search([0.0] * 8, k=5)


def test_streaming_memory_budget_writes_a_failure_receipt(tmp_path):
    receipt = run(_args(tmp_path, max_rss_mb=0.001))
    assert receipt["failures"]
    assert receipt["failures"][0]["code"] == "memory_budget"
    validate_result(receipt)


def test_hdf5_streaming_recomputes_truth_for_a_subset(tmp_path):
    # Optional HDF5 streaming test needs h5py; skip this test when h5py is absent.
    h5py = pytest.importorskip("h5py")
    rng = np.random.default_rng(5)
    path = tmp_path / "corpus.h5"
    with h5py.File(path, "w") as handle:
        handle.create_dataset("train", data=rng.normal(size=(200, 8)).astype("float32"))
        handle.create_dataset("test", data=rng.normal(size=(5, 8)).astype("float32"))
    args = _args(
        tmp_path,
        corpus="sift1m",
        data_dir=str(path),
        count=100,
        shards=2,
        batch=32,
        compact=False,
    )
    receipt = run(args)
    assert receipt["failures"] == []
    assert receipt["corpus"]["subset"] is True
    assert receipt["metrics"]["recall_at_10"] == 1.0
    validate_result(receipt)


def test_hdf5_corpus_name_is_explicit(tmp_path):
    rng = np.random.default_rng(9)
    path = tmp_path / "corpus.h5"
    _write_hdf5(
        path,
        rng.normal(size=(200, 8)).astype("float32"),
        rng.normal(size=(5, 8)).astype("float32"),
    )
    full = run(
        _args(
            tmp_path,
            corpus="sift10m",
            data_dir=str(path),
            count=200,
            shards=2,
            batch=32,
            compact=False,
            root=str(tmp_path / "full"),
            out=str(tmp_path / "full.json"),
        )
    )
    assert full["corpus"]["name"] == "sift10m"
    assert "subset" not in full["corpus"]

    subset = run(
        _args(
            tmp_path,
            corpus="sift10m",
            data_dir=str(path),
            count=100,
            shards=2,
            batch=32,
            compact=False,
            root=str(tmp_path / "subset"),
            out=str(tmp_path / "subset.json"),
        )
    )
    assert subset["corpus"]["name"] == "sift10m-subset"
    assert subset["corpus"]["subset"] is True

    deep = run(
        _args(
            tmp_path,
            corpus="deep10m",
            data_dir=str(path),
            count=200,
            shards=2,
            batch=32,
            compact=False,
            root=str(tmp_path / "deep"),
            out=str(tmp_path / "deep.json"),
        )
    )
    assert deep["corpus"]["name"] == "deep10m"
    assert "subset" not in deep["corpus"]


def test_hdf5_preflight_rejects_query_dim_mismatch(tmp_path):
    rng = np.random.default_rng(10)
    path = tmp_path / "corpus.h5"
    _write_hdf5(
        path,
        rng.normal(size=(20, 8)).astype("float32"),
        rng.normal(size=(5, 7)).astype("float32"),
    )
    with pytest.raises(SystemExit, match="test dim 7 does not match train dim 8"):
        run(_args(tmp_path, corpus="sift10m", data_dir=str(path), count=20, shards=2))


def test_hdf5_preflight_rejects_short_train(tmp_path):
    rng = np.random.default_rng(11)
    path = tmp_path / "corpus.h5"
    _write_hdf5(
        path,
        rng.normal(size=(10, 8)).astype("float32"),
        rng.normal(size=(5, 8)).astype("float32"),
    )
    with pytest.raises(SystemExit, match=r"--count 20 exceeds the corpus \(10\)"):
        run(_args(tmp_path, corpus="sift10m", data_dir=str(path), count=20, shards=2))


def test_hdf5_preflight_rejects_too_many_queries(tmp_path):
    rng = np.random.default_rng(12)
    path = tmp_path / "corpus.h5"
    _write_hdf5(
        path,
        rng.normal(size=(20, 8)).astype("float32"),
        rng.normal(size=(2, 8)).astype("float32"),
    )
    with pytest.raises(SystemExit, match=r"--queries 5 exceeds test rows \(2\)"):
        run(_args(tmp_path, corpus="sift10m", data_dir=str(path), count=20, shards=2))


def test_hdf5_preflight_rejects_short_neighbors(tmp_path):
    rng = np.random.default_rng(13)
    path = tmp_path / "corpus.h5"
    _write_hdf5(
        path,
        rng.normal(size=(20, 8)).astype("float32"),
        rng.normal(size=(5, 8)).astype("float32"),
        rng.integers(0, 20, size=(2, 10)).astype("int64"),
    )
    with pytest.raises(SystemExit, match="neighbors shape does not cover"):
        run(_args(tmp_path, corpus="sift10m", data_dir=str(path), count=20, shards=2))


def test_resume_skips_completed_shards(tmp_path):
    args = _args(tmp_path)
    first = run(args)
    assert first["failures"] == []
    args.resume = True

    def factory():
        raise AssertionError("resume rebuilt a completed shard")

    from experiments.stream_scale import build_shards
    from mycelium.store.sharding import ShardSpec

    resumed = build_shards(args, ShardSpec(8, 4), 8, factory)
    assert [entry["id"] for entry in resumed["entries"]] == [0, 1, 2, 3]
    assert resumed["snapshot_total"] == first["metrics"]["index_bytes"]


def test_isolated_shards_build_the_same_database(tmp_path):
    receipt = run(_args(tmp_path, isolate_shards=True))
    assert receipt["failures"] == []
    assert receipt["metrics"]["recall_at_10"] == 1.0
    assert sum(entry["count"] for entry in receipt["shards"]) == 400
    validate_result(receipt)


def test_parallel_search_matches_sequential_search(tmp_path):
    receipt = run(_args(tmp_path, search_workers=4))
    assert receipt["failures"] == []
    assert receipt["metrics"]["recall_at_10"] == 1.0
    assert receipt["config"]["search_workers"] == 4
    assert receipt["metrics"]["latency_basis"] == "parallel_sum_shard_ms"
    validate_result(receipt)


def test_parallel_search_groups_shards_without_loading_all(tmp_path):
    receipt = run(_args(tmp_path, search_workers=2))
    assert receipt["failures"] == []
    assert receipt["metrics"]["recall_at_10"] == 1.0
    assert receipt["config"]["search_workers"] == 2
    assert receipt["metrics"]["latency_basis"] == "parallel_sum_shard_ms"
    validate_result(receipt)


def test_parallel_search_keeps_only_one_group_resident(monkeypatch, tmp_path):
    class _Store:
        index_name = "flat"
        auto_flush = True
        live = 0
        peak = 0

        def __init__(self):
            type(self).live += 1
            type(self).peak = max(type(self).peak, type(self).live)

        def __del__(self):
            type(self).live -= 1

        def warm_search(self):
            return None

        def nearest(self, vector, k=10, **kwargs):
            return []

    monkeypatch.setattr(stream_scale.MyceliumKV, "load", lambda path: _Store())
    args = Namespace(
        root=str(tmp_path),
        max_rss_mb=0.0,
        search_workers=2,
        index="flat",
        nprobe=None,
        batch_queries=False,
        warmup=False,
    )
    query = np.zeros((1, 8), dtype=np.float32)
    truth = np.zeros((1, 10), dtype=np.int64)
    entries = [{"file": f"shard-{number}.npz"} for number in range(4)]
    stream_scale._parallel_search_shards(args, entries, query, truth, 10)
    assert _Store.peak <= 2


def test_parallel_search_stops_at_memory_budget(monkeypatch, tmp_path):
    class _Store:
        index_name = "flat"
        auto_flush = True

        def warm_search(self):
            return None

    monkeypatch.setattr(stream_scale.MyceliumKV, "load", lambda path: _Store())
    args = Namespace(
        root=str(tmp_path),
        max_rss_mb=0.001,
        search_workers=2,
        index="flat",
    )
    query = np.zeros((1, 8), dtype=np.float32)
    truth = np.zeros((1, 10), dtype=np.int64)
    with pytest.raises(stream_scale.MemoryBudgetError, match="loading shards"):
        stream_scale._parallel_search_shards(
            args, [{"file": "shard-000.npz"}], query, truth, 10
        )


def test_parallel_isolated_shards_build_the_same_database(tmp_path):
    receipt = run(_args(tmp_path, isolate_shards=True, workers=2))
    assert receipt["failures"] == []
    assert receipt["metrics"]["recall_at_10"] == 1.0
    assert sum(entry["count"] for entry in receipt["shards"]) == 400
    assert receipt["config"]["workers"] == 2
    validate_result(receipt)
    root = tmp_path / "shards"
    meta = json.loads((root / "build_meta.json").read_text(encoding="utf-8"))
    assert meta["lane_visibility"] == "public"
    assert not list(root.glob("build_meta.*.json"))
    assert ShardedDB(root, readonly=True).storage["lane_visibility"] == "public"


def test_search_shards_passes_nprobe_and_candidates(monkeypatch, tmp_path):
    seen = []

    class _Store:
        index_name = "e8ivf"
        auto_flush = True

        def nearest(self, vector, k=10, **kwargs):
            seen.append(kwargs)
            return []

    monkeypatch.setattr(stream_scale.MyceliumKV, "load", lambda path: _Store())
    args = Namespace(
        root=str(tmp_path),
        nprobe=4,
        candidates=150,
        max_rss_mb=0.0,
        index="e8ivf",
    )
    query = np.zeros((2, 8), dtype=np.float32)
    truth = np.zeros((2, 10), dtype=np.int64)
    search_shards(args, [{"file": "shard-000.npz"}], query, truth, 10)
    assert seen == [{"nprobe": 4, "candidates": 150}] * 2


def test_shard_command_forwards_graph_options(tmp_path):
    args = _args(
        tmp_path,
        index="graph",
        graph_m=32,
        graph_ef_construction=100,
        graph_ef_search=64,
    )
    command = stream_scale._shard_command(args, 0)
    assert command[command.index("--graph-m") + 1] == "32"
    assert command[command.index("--graph-ef-construction") + 1] == "100"
    assert command[command.index("--graph-ef-search") + 1] == "64"


def test_main_parses_graph_and_batch(monkeypatch, tmp_path):
    captured = {}

    def fake_run(args):
        captured["args"] = args
        return {
            "corpus": {"name": "synthetic", "count": 0},
            "config": {"shards": 1},
            "metrics": {"recall_at_10": 0.0, "p50_ms": 0.0, "qps": 0.0},
        }

    monkeypatch.setattr(stream_scale, "run", fake_run)
    out = tmp_path / "out.json"
    assert (
        stream_scale.main(
            [
                "--index",
                "graph",
                "--batch-queries",
                "--graph-m",
                "32",
                "--graph-ef-search",
                "64",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert captured["args"].index == "graph"
    assert captured["args"].batch_queries is True
    assert captured["args"].graph_m == 32
    assert captured["args"].graph_ef_search == 64
