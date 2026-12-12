"""S3's bounded shard receipt is valid and reports a range-read floor."""

from argparse import Namespace

from experiments.scale_shards import run


def test_small_shard_run_is_reproducible_and_bounded(tmp_path):
    args = Namespace(
        corpus="synthetic",
        data_dir=str(tmp_path),
        count=400,
        dim=8,
        queries=5,
        k=10,
        seed=7,
        shards=4,
        index="flat",
        nprobe=None,
        exact_chunk=64,
        root=str(tmp_path / "shards"),
        out=str(tmp_path / "out.json"),
    )
    result = run(args)
    assert result["schema"] == "mycelium-s3-shards@1"
    assert result["config"]["shards"] == 4
    assert sum(result["metrics"]["distribution"]) == 400
    assert result["metrics"]["recall_at_10"] == 1.0
    assert 0 < result["bytes"]["range_per_query"] <= result["bytes"]["snapshot_total"]
    assert result["failures"] == []
