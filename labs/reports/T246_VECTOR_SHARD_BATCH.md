# T246 - Batched vector-shard search and faster routing

## Problem

`ShardedDB.search_batch(..., batch_queries=True)` and `ShardedSearch` could
share one index batch call per shard, but the vector-partitioned product handle,
`VectorShardedDB`, only searched one query at a time. A vector-sharded
deployment therefore routed every query separately and could not use
`nearest_batch()`.

The same module also routed large record sets and trained k-means centroids
with per-row Python loops or `N x D` broadcast temporaries:

- `VectorShardSpec.distances_batch()` built a full `(chunk, shards, dim)`
  temporary for every L2 chunk.
- `train_vector_shards()` built an `N x D` temporary for each k-means++
  candidate and `_nearest_distances()` built one for every chunk and iteration.
- `partition_records()` called `shard_for()` once per record, so 20,000
  records paid 20,000 small NumPy calls.

## Change

- **`VectorShardedDB.search_batch(queries, k=10, *, nprobe=None,
  index_nprobe=None, search_workers=None, batch_queries=False, **kwargs)`**
  returns one top-k list per query in input order. The default keeps the
  per-query `search()` path. `batch_queries=True` routes all queries with one
  `route_batch()` pass, groups query indices by routed shard, sends each shard
  one `nearest_batch()` call, and merges each query by `(distance, key)`.
  `search_workers` runs routed shard groups in parallel and keeps the same
  order. Empty input returns `[]`; invalid `k`, `batch_queries`,
  `search_workers`, `index_nprobe`, or query shape fails closed. `nprobe`
  routing and `index_nprobe` per-shard probing keep their separate meanings.
- **`VectorShardSpec.route_batch(vectors, nprobe=None)`** returns one routed
  shard list per query. It validates `nprobe`, uses one batched centroid
  distance pass, and returns the same order as looping `route()`.
- **`distances()` / `distances_batch()`** now share one dot-product block
  calculation. Squared L2 distances are clipped at zero and computed in one
  matrix product instead of a 3-D broadcast temporary; cosine routing reuses
  centroid norms across chunks.
- **`train_vector_shards()` / `_nearest_distances()`** use the same dot-product
  form with one norm pass per call. The seeded k-means++ initialization updates
  nearest distances with a matrix-vector product instead of an `N x D`
  subtraction temporary. Deterministic routing results are unchanged on both
  benchmark datasets (same `spec_hash` before and after).
- **`partition_records()`** validates and routes records in 8,192-record chunks
  with one batched distance pass per chunk. Output groups and record order are
  unchanged.
- **`experiments/vector_shard_batch.py`** measures per-query `search()` against
  `search_batch(..., batch_queries=True)` on a clustered or Gaussian corpus and
  records exact recall, key/shard parity, build time, open time, training time,
  partition time, and route-batch time.
- **`docs/VECTOR_SHARDS.md`** documents `route_batch()`, chunked
  `partition_records()`, and `VectorShardedDB.search_batch()`.

## Measurements

Host: shared 2-core container with 3.8 GB RAM (AMD Ryzen 7 3800X host CPU).
Times are from alternating baseline/candidate runs on the same workload; the
shared host is noisy, so small differences are not meaningful.

### Training, routing, and partitioning

Baseline is `HEAD` (`548f24f`) extracted with `git archive HEAD mycelium` into
`/tmp/perf5_base`; candidate is this branch. Two alternating trials each.

| Measure | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: |
| `train_vector_shards`, 50k clustered x 64D, 8 shards, 25 iterations | 0.264-0.509 s | 0.057-0.061 s | 4.3-8.9x faster |
| `train_vector_shards`, 100k Gaussian x 64D, 8 shards, 25 iterations | 4.723-5.718 s | 1.144-1.290 s | 3.7-5.0x faster |
| `route_batch`, 100 queries (`route` loop on baseline) | 0.00253-0.00285 s | 0.00020-0.00025 s | 10-14x faster |
| `partition_records`, 20k records | 0.494-0.564 s | 0.083-0.106 s | 4.7-6.8x faster |

A dedicated 100k Gaussian training pair took 6.054 s on the baseline and
1.42 s on the branch (4.3x) and produced the same `spec_hash`
(`93cfb680c81bb990d68a8a6e0b383f85c5504b3f66d7012650986293cfa705bd`). The
50k clustered benchmark spec hash is also unchanged
(`172a42baca5ae9da5ec931fc4bf2e89d05e6dd8e7d6e8eedf70117909ee59b06`).

### Batched search

Receipt: `labs/data/vector_shard_batch_t246.json`. Corpus: 50,000 clustered
64D vectors, 8 clusters, 8 vector shards, flat index, 100 queries, k=10,
`nprobe` 2 or 8, workers 1/2/4. Build (put_many + flush) took 4.593 s, open
took 0.178 s, training took 0.082 s, and 20k-record partitioning took
0.109 s.

| Workers | nprobe | Per-query QPS | Batch QPS | Batch wall | Batch speedup | Recall@10 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 529.86 | 2360.25 | 42.368 ms | 4.454x | 1.000 |
| 1 | 8 | 147.49 | 535.81 | 186.633 ms | 3.633x | 1.000 |
| 2 | 2 | 1122.66 | 2461.65 | 40.623 ms | 2.193x | 1.000 |
| 2 | 8 | 224.23 | 596.31 | 167.697 ms | 2.659x | 1.000 |
| 4 | 2 | 885.51 | 1608.87 | 62.155 ms | 1.817x | 1.000 |
| 4 | 8 | 212.14 | 547.54 | 182.636 ms | 2.581x | 1.000 |

Every row returned the same keys and shards as the per-query path
(`matches_identical: true`) and recalled the exact top-10. The batch path won
at every worker and probe count; one worker gained the most because the batch
index path only pays Python fanout overhead once per shard.

## Reproduce

```bash
python -m experiments.vector_shard_batch \
  --corpus clustered --count 50000 --dim 64 --shards 8 --clusters 8 \
  --queries 100 --k 10 --seed 20261218 --spec-seed 5 \
  --workers 1,2,4 --nprobe 2,8 --index flat \
  --out labs/data/vector_shard_batch_t246.json
```

Training, routing, and partitioning baseline comparison:

```bash
git archive HEAD mycelium | tar -x -C /tmp/perf5_base
PYTHONPATH=/tmp/perf5_base python3 /tmp/perf5_bench.py baseline
PYTHONPATH=. python3 /tmp/perf5_bench.py candidate
```

`/tmp/perf5_bench.py` is the temporary measurement script used for the
alternating baseline/candidate table; `experiments/vector_shard_batch.py` is
the committed reproducer for the search receipt and also times training,
partitioning, and route-batching.

## Limits

- `search_batch(batch_queries=True)` forwards index search options through
  `nearest_batch()`, so the options supported depend on the shard index (for
  example `nprobe` on IVF shards or `ef_search` on graph shards). It is not a
  payload-filter batch path.
- Recall is still controlled by routing (`nprobe`) and the per-shard index;
  batching changes throughput and does not change the routed candidate set.
- Routing spec training still loads the full input corpus into memory, as
  before. `partition_records()` is chunked, but `train_vector_shards()` is not.
- Centroids remain static; retraining is still an explicit rebuild.

## Verification

- `tests/test_vector_shard_batch.py` covers `route_batch()` against looping
  `route()`, chunked `partition_records()`, batch search parity with
  per-query/default paths, parallel vs sequential batch output, duplicate
  queries, validation errors, `index_nprobe` forwarding on IVF shards, and the
  experiment receipt.
- Existing `tests/test_vector_shard.py`, `tests/test_vector_fanout.py`,
  `tests/test_sharding.py`, `tests/test_l2.py`, and
  `tests/test_rd_p2_shard_engine.py` pass.
- Full-suite results are recorded in the PR body and `labs/TASKS.md` handoff.
