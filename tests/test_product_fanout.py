from argparse import Namespace

import argparse

import pytest

from experiments import product_fanout
from experiments.stream_scale import _synthetic_block
from mycelium.store.sharding import ShardedDB


def test_product_fanout_matches_exact_flat_search(tmp_path):
    vectors = _synthetic_block(0, 0, 200, 8)
    db = ShardedDB(tmp_path, dim=8, shards=2)
    try:
        db.put_many([str(index) for index in range(len(vectors))], vectors)
        db.flush()
    finally:
        db.close()

    args = Namespace(
        root=tmp_path,
        corpus="synthetic",
        data_dir="",
        count=len(vectors),
        dim=8,
        queries=5,
        k=5,
        seed=0,
        batch=50,
        exact_chunk=1000,
        workers=[1, 2],
        ef_search=32,
        nprobe=None,
        index_only=False,
        warmup=True,
        max_rss_mb=0,
        resident_shards=None,
        no_verify_checksums=False,
    )
    receipt = product_fanout.run(args)
    assert receipt["schema"] == "mycelium-product-fanout@1"
    assert receipt["count"] == len(vectors)
    assert [result["workers"] for result in receipt["results"]] == [1, 2]
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])


def test_product_fanout_bounded_matches_flat_search(tmp_path):
    vectors = _synthetic_block(0, 0, 200, 8)
    db = ShardedDB(tmp_path, dim=8, shards=2)
    try:
        db.put_many([str(index) for index in range(len(vectors))], vectors)
        db.flush()
    finally:
        db.close()

    args = Namespace(
        root=tmp_path,
        corpus="synthetic",
        data_dir="",
        count=len(vectors),
        dim=8,
        queries=5,
        k=5,
        seed=0,
        batch=50,
        exact_chunk=1000,
        workers=[1, 2],
        ef_search=32,
        nprobe=None,
        index_only=False,
        warmup=True,
        max_rss_mb=0,
        resident_shards=1,
        no_verify_checksums=False,
    )
    receipt = product_fanout.run(args)
    assert receipt["bounded"] is True
    assert receipt["resident_shards"] == 1
    assert receipt["mode"] == "bounded-vectors"
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])
    assert all("load_s" in result for result in receipt["results"])


def test_product_fanout_bounded_batch_matches_flat_search(tmp_path):
    vectors = _synthetic_block(0, 0, 200, 8)
    db = ShardedDB(tmp_path, dim=8, shards=2)
    try:
        db.put_many([str(index) for index in range(len(vectors))], vectors)
        db.flush()
    finally:
        db.close()

    args = Namespace(
        root=tmp_path,
        corpus="synthetic",
        data_dir="",
        count=len(vectors),
        dim=8,
        queries=5,
        k=5,
        seed=0,
        batch=50,
        exact_chunk=1000,
        workers=[1, 2],
        ef_search=32,
        nprobe=None,
        index_only=False,
        warmup=True,
        max_rss_mb=0,
        resident_shards=1,
        no_verify_checksums=False,
        batch_queries=True,
    )
    receipt = product_fanout.run(args)
    assert receipt["mode"] == "bounded-batch-vectors"
    assert receipt["batch_queries"] is True
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])
    assert all(result["batch_ms"] >= 0 for result in receipt["results"])
    assert all(result["qps"] > 0 for result in receipt["results"])


def test_product_fanout_batch_matches_flat_search(tmp_path):
    vectors = _synthetic_block(0, 0, 200, 8)
    db = ShardedDB(tmp_path, dim=8, shards=2)
    try:
        db.put_many([str(index) for index in range(len(vectors))], vectors)
        db.flush()
    finally:
        db.close()

    args = Namespace(
        root=tmp_path,
        corpus="synthetic",
        data_dir="",
        count=len(vectors),
        dim=8,
        queries=5,
        k=5,
        seed=0,
        batch=50,
        exact_chunk=1000,
        workers=[1, 2],
        ef_search=32,
        nprobe=None,
        index_only=False,
        warmup=True,
        max_rss_mb=0,
        resident_shards=None,
        no_verify_checksums=False,
        batch_queries=True,
    )
    receipt = product_fanout.run(args)
    assert receipt["mode"] == "batch-vectors"
    assert receipt["batch_queries"] is True
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])
    assert all(result["batch_ms"] >= 0 for result in receipt["results"])
    assert all(result["qps"] > 0 for result in receipt["results"])


def test_product_fanout_resident_cache_receipt(tmp_path):
    vectors = _synthetic_block(0, 0, 200, 8)
    db = ShardedDB(tmp_path, dim=8, shards=2)
    try:
        db.put_many([str(index) for index in range(len(vectors))], vectors)
        db.flush()
    finally:
        db.close()

    args = Namespace(
        root=tmp_path,
        corpus="synthetic",
        data_dir="",
        count=len(vectors),
        dim=8,
        queries=5,
        k=5,
        seed=0,
        batch=50,
        exact_chunk=1000,
        workers=[1],
        ef_search=32,
        nprobe=None,
        index_only=False,
        warmup=True,
        max_rss_mb=0,
        resident_shards=1,
        resident_cache=True,
        no_verify_checksums=False,
        batch_queries=True,
    )
    receipt = product_fanout.run(args)
    assert receipt["resident_cache"] is True
    assert receipt["bounded"] is True
    assert all(result["recall_at_k"] == 1.0 for result in receipt["results"])


def test_product_fanout_workers_parser():
    assert product_fanout._workers("1,2,4") == [1, 2, 4]
    with pytest.raises(argparse.ArgumentTypeError):
        product_fanout._workers("0")
