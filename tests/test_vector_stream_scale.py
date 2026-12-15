from types import SimpleNamespace

from experiments.vector_stream_scale import _clustered_chunks, run


def test_clustered_chunks_are_deterministic_and_contiguous():
    first = list(_clustered_chunks(3000, 8, 1000, 7))
    second = list(_clustered_chunks(3000, 8, 1000, 7))
    assert [start for start, _ in first] == [0, 1000, 2000]
    for (_, left), (_, right) in zip(first, second):
        assert (left == right).all()


def test_vector_stream_receipt_is_valid(tmp_path):
    args = SimpleNamespace(
        corpus="clustered",
        count=2000,
        dim=8,
        queries=10,
        k=5,
        seed=11,
        shards=2,
        train_sample=500,
        train_iterations=3,
        batch=500,
        index="flat",
        nprobe=1,
        nlist=None,
        candidates=None,
        compact=True,
        warm_index=False,
        max_rss_mb=0.0,
        exact_chunk=1000,
        root=tmp_path / "root",
        portable=tmp_path / "portable",
        out=None,
    )
    result = run(args)
    assert result["schema"] == "mycelium-scale-run@1"
    assert result["corpus"]["name"] == "synthetic-clustered"
    assert result["metrics"]["count"] == 2000
    assert result["metrics"]["index_bytes"] > 0
    assert result["metrics"]["bytes_per_query"] > 0
    assert result["metrics"]["recall_at_10"] > 0.5
