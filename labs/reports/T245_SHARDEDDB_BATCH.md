# T245 - Batched `ShardedDB` search

## Problem

`ShardedSearch.search_batch(..., batch_queries=True)` let a bounded resident
group share one `nearest_batch()` call per shard. The all-resident product
handle, `ShardedDB`, still looped one query at a time through `search()`, so a
product deployment could not use the same index batch path.

## Change

`ShardedDB.search_batch(queries, k=10, search_workers=None,
batch_queries=False)` returns one top-k list per query in input order.

- The default keeps the existing per-query `search()` path, including its
  `search_workers` behavior.
- `batch_queries=True` sends the whole query list to each shard's
  `nearest_batch()` once, then merges each query by `(distance, key)` and keeps
  `k`.
- Parallel fanout uses the same `_pool_for()` path as `search`; sequential and
  parallel results are identical.
- Empty query lists return `[]`; invalid `search_workers` and non-boolean
  `batch_queries` fail closed.

`experiments/product_fanout.py --batch-queries` now measures the all-resident
`ShardedDB` path and reports `batch_ms` plus batch QPS. Before this change the
flag only reached the bounded `ShardedSearch` harness.

## True SIFT 1M

8 compact graph shards, `M=12`, `efConstruction=160`, `efSearch=256`, 1,000,000
vectors, 100 queries, 1.000 recall@10. The full-vector product handle loaded in
5.56 s at 2.49 GB RSS.

| Workers | Per-query QPS | Per-query p50 | Batch QPS | Batch wall | Batch speedup |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 272.99 | 3.79 ms | 876.45 | 114.1 ms | 3.21x |
| 2 | 439.62 | 2.30 ms | 875.66 | 114.2 ms | 1.99x |
| 4 | 594.01 | 1.65 ms | 928.17 | 107.7 ms | 1.56x |
| 8 | 513.00 | 1.91 ms | 838.87 | 119.2 ms | 1.64x |

Batch wall is the whole 100-query list, not a per-query p50. The batch path
wins most at one worker and still wins at the best per-query worker count. Four
workers are the measured optimum for both modes on this host.

Receipts:

- `labs/data/stream_sift1m_build_t245.json`
- `labs/data/product_fanout_sift1m_vectors_t245.json`
- `labs/data/product_fanout_sift1m_batch_t245.json`

## Reproduce

```bash
python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --shards 8 \
  --index graph --graph-m 12 --graph-ef-construction 160 \
  --graph-ef-search 256 --compact --warm-index \
  --isolate-shards --workers 2 \
  --root /tmp/t245-sift1m --out /tmp/t245-sift1m-build.json

python -m experiments.product_fanout \
  --root /tmp/t245-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 1,2,4,8 \
  --ef-search 256 --warmup \
  --out labs/data/product_fanout_sift1m_vectors_t245.json

python -m experiments.product_fanout \
  --root /tmp/t245-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 1,2,4,8 \
  --ef-search 256 --warmup --batch-queries \
  --out labs/data/product_fanout_sift1m_batch_t245.json
```

## Limits

The 10M full-vector product handle still does not fit the 15 GB test host
because it decodes every shard. Use `ShardedSearch` with bounded residency for
that set. `ShardedDB.search_batch(batch_queries=True)` passes index search
options through `nearest_batch`; it is not a payload-filter batch path.

## Verification

- `tests/test_sharding.py` compares batched, per-query, and default results,
  checks parallel vs sequential batch output, and covers empty/invalid input.
- `tests/test_product_fanout.py` covers the all-resident `--batch-queries`
  receipt mode.
- Docs link check and release-version check pass.
