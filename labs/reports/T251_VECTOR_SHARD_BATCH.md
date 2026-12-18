# T251-PERF - Batched vector-shard search and faster routing

## Problem

`ShardedDB.search_batch(..., batch_queries=True)` and `ShardedSearch` could
share one index batch call per shard, but the vector-partitioned product handle,
`VectorShardedDB`, only searched one query at a time. A vector-sharded
deployment therefore routed every query separately and could not use
`nearest_batch()`.

The same module also routed large record sets and trained k-means centroids
with per-row Python loops or repeated full-size temporaries:

- `train_vector_shards()` built an `N x D` temporary for each k-means++
  candidate and `_nearest_distances()` built an `N x shards x D` temporary for
  every chunk and iteration.
- `partition_records()` called `shard_for()` once per record, so 20,000
  records paid 20,000 small NumPy calls.
- `distances_batch()` recomputed centroid norms for every cosine chunk.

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
  Validation order matches `search()`: `k=0` returns empty rows before worker
  or index-probe checks.
- **`VectorShardSpec.route_batch(vectors, nprobe=None)`** returns one routed
  shard list per query. It validates `nprobe`, uses one batched centroid
  distance pass, and returns the same order as looping `route()`.
- **`distances()` / `distances_batch()`** keep the exact subtraction formula
  for L2 distances. A dot-product form was tried and rejected: at large vector
  offsets, `||x||^2 + ||c||^2 - 2 x.c` cancels and can collapse distinct
  centroids. `distances_batch()` still chunks memory and now computes cosine
  centroid norms once per call.
- **`train_vector_shards()` / `_nearest_distances()`** rank centers with a
  dot-product pass guarded by a floating-point error bound. Rows whose best
  and second-best scores are within the bound (large offsets or near ties) are
  reranked with the exact subtraction formula, and the returned nearest
  distance is always recomputed exactly. K-means++ initialization uses chunked
  exact squared distances to keep memory bounded and preserve large-offset
  behavior. Both benchmark datasets keep the same `spec_hash` as the baseline.
- **`partition_records()`** validates and routes records in 8,192-record chunks
  with one batched distance pass per chunk. Output groups and record order are
  unchanged.
- **`experiments/vector_shard_batch.py`** measures per-query `search()` against
  `search_batch(..., batch_queries=True)` on a clustered or Gaussian corpus and
  records exact recall, key/shard parity, build time, open time, training time,
  partition time, and route-batch time.
- **`experiments/vector_shard_routing_bench.py`** is the committed baseline
  comparison for training, routing, and partitioning. It prints the measured
  times and spec hashes for both synthetic corpora.
- **`experiments/scale_run.py`** passes `-c safe.directory=*` to `git
  rev-parse` so receipts record the commit hash in shared checkouts.
- **`docs/VECTOR_SHARDS.md`** documents `route_batch()`, chunked
  `partition_records()`, and `VectorShardedDB.search_batch()`.

## Measurements

Host: shared 2-core container with 3.8 GB RAM (AMD Ryzen 7 3800X host CPU).
Times are from alternating baseline/candidate runs with
`experiments/vector_shard_routing_bench.py` on the same workload; the shared
host is noisy, so small differences are not meaningful.

### Training, routing, and partitioning

Baseline is `548f24f` extracted with `git archive 548f24f mycelium` into
`/tmp/perf5_base`; candidate is this branch.

| Measure | Baseline | Candidate | Change |
| --- | ---: | ---: | ---: |
| `train_vector_shards`, 50k clustered x 64D, 8 shards, 25 iterations | 0.256-0.271 s | 0.109-0.120 s | 2.1-2.5x faster |
| `train_vector_shards`, 100k Gaussian x 64D, 8 shards, 25 iterations | 4.569-4.676 s | 1.794-1.851 s | 2.5-2.6x faster |
| `route_batch`, 100 queries (`route` loop on baseline) | 0.00292-0.00294 s | 0.00028-0.00039 s | 7.5-10x faster |
| `partition_records`, 20k records | 0.547-0.569 s | 0.108-0.114 s | 4.8-5.3x faster |

The 50k clustered spec hash is unchanged
(`172a42baca5ae9da5ec931fc4bf2e89d05e6dd8e7d6e8eedf70117909ee59b06`). The 100k
Gaussian spec hash is also unchanged
(`8583b2864b0a931e1ce2ead1e6dc924fdfee099b4845a9d258be0be5c83fb0a4`).

### Batched search

Receipt: `labs/data/vector_shard_batch_t251.json`. Corpus: 50,000 clustered
64D vectors, 8 clusters, 8 vector shards, flat index, 100 queries, k=10,
`nprobe` 2 or 8, workers 1/2/4. Build (put_many + flush) took 4.0 s, open
took 0.213 s, training took 0.123 s, and 20k-record partitioning took 0.0998 s.

| Workers | nprobe | Per-query QPS | Batch QPS | Batch wall | Batch speedup | Recall@10 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | 871.38 | 2590.59 | 38.601 ms | 2.973x | 1.000 |
| 1 | 8 | 301.13 | 773.23 | 129.328 ms | 2.568x | 1.000 |
| 2 | 2 | 1348.42 | 1578.83 | 63.338 ms | 1.171x | 1.000 |
| 2 | 8 | 366.50 | 657.77 | 152.029 ms | 1.795x | 1.000 |
| 4 | 2 | 1198.46 | 1449.52 | 68.988 ms | 1.209x | 1.000 |
| 4 | 8 | 310.72 | 588.85 | 169.822 ms | 1.895x | 1.000 |

Every row returned the same keys and shards as the per-query path
(`matches_identical: true`) and recalled the exact top-10. Tests also confirm
that payloads are preserved. The batch path won
at every worker and probe count in this receipt; one worker gained the most
because the batch index path only pays Python fanout overhead once per shard.
The shared host is noisy, so the smaller margins are approximate.

## Reproduce

```bash
python -m experiments.vector_shard_batch \
  --corpus clustered --count 50000 --dim 64 --shards 8 --clusters 8 \
  --queries 100 --k 10 --seed 20261218 --spec-seed 5 \
  --workers 1,2,4 --nprobe 2,8 --index flat \
  --out labs/data/vector_shard_batch_t251.json
```

Training, routing, and partitioning baseline comparison:

```bash
mkdir -p /tmp/perf5_base
git archive 548f24f mycelium | tar -x -C /tmp/perf5_base
PYTHONPATH=/tmp/perf5_base python3 experiments/vector_shard_routing_bench.py
PYTHONPATH=. python3 experiments/vector_shard_routing_bench.py
```

`experiments/vector_shard_routing_bench.py` prints JSON with the measured
times and spec hashes. Run the baseline and candidate commands alternately to
reduce shared-host noise.

## Limits

- `search_batch(batch_queries=True)` forwards index search options through
  `nearest_batch()`, so the options supported depend on the shard index (for
  example `nprobe` on IVF shards or `ef_search` on graph shards). It is not a
  payload-filter batch path.
- Recall is still controlled by routing (`nprobe`) and the per-shard index;
  batching changes throughput and does not change the routed candidate set.
- Routing spec training still loads the full input corpus into memory, as
  before. `partition_records()` is chunked, but `train_vector_shards()` is not.
- The guarded dot-product ranking falls back to exact reranking for rows near
  ties or at large offsets, so worst-case training speed approaches the exact
  scan.
- Centroids remain static; retraining is still an explicit rebuild.

## Verification

- `tests/test_vector_shard_batch.py` covers `route_batch()` against looping
  `route()`, chunked `partition_records()` across the 8,192-record boundary,
  batch search parity with per-query/default paths including payloads, parallel
  vs sequential batch output, duplicate queries, validation errors and `k=0`
  validation order, `index_nprobe` forwarding on IVF shards, large-offset
  exact distances/routing/training/partitioning, and the experiment receipt.
- Existing `tests/test_vector_shard.py`, `tests/test_vector_fanout.py`,
  `tests/test_sharding.py`, `tests/test_l2.py`, and
  `tests/test_rd_p2_shard_engine.py` pass.
- Full-suite results are recorded in the PR body and `labs/TASKS.md` handoff.
