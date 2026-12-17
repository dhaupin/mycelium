# T234: bounded parallel shard fanout for graph search

Status: measured on true SIFT 1M and 10M. Bounded residency makes the 10M
four-worker path succeed; an index-only graph load makes all eight 10M shards
fit and improves both latency and RSS.

## Question

The graph lane searches eight shards one after another. On a four-core host,
one query uses one core while three sit idle. Can a bounded thread pool search
the shards concurrently and cut single-query latency without changing results
or loading every shard at once?

## Change

`experiments/stream_scale.py` adds `--search-workers N`.

- `N=1` keeps the existing sequential path. Shards are opened one at a time.
- `N>1` partitions the shard list into groups of `N`. Only one group is resident:
  load it, warm each index, search the group with a `ThreadPoolExecutor`,
  release it, then load the next group.
- A query's latency is the sum of its per-group searches. Results merge by
  `(distance, key)`, so top-k is identical to the sequential path.
- GC is paused during timed search and collected between groups. Without that,
  a 100-query 10M run showed 88-164 ms p99 spikes from garbage collection.
- The RSS guard runs after every shard load and raises `MemoryBudgetError`, so
  an oversized group fails closed instead of taking down the host.
- The receipt records `search_workers` and a truthful latency basis:
  `parallel_sum_shard_ms` for single queries and
  `parallel_sum_shard_batch_ms` for batch queries.
- Batch search stays available, but parallel batch fanout is not the default:
  FAISS already parallelizes a batch call, and the extra pool contends with it.

This report measures the harness path. T235 later added `search_workers` and
read-only `load_vectors=False` for graph shards to `ShardedDB` and
`VectorShardedDB`, and T236 measured that product path directly. `stream_scale`
still keeps only one group of N shards resident; `ShardedDB` loads every shard
at open.

## Setup

- True SIFT 10M from the BigANN HDF5 corpus; 1M is the first 1M rows of the
  same file, 100 queries, exact L2 truth.
- 8 compact key-hash shards, `graph`, `M=12`, `efConstruction=160`,
  `efSearch=256`, warmed indexes.
- 4 vCPU, 15.6 GB host.
- 10M build wall is 2,153 s from the sequential receipt; parallel receipts
  reuse the same shard files with `--resume`.

## 1M results

| search workers | recall@10 | p50 | p95 | p99 | QPS | search RSS | cold start |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (sequential) | 1.000 | 3.67 ms | 4.28 ms | 4.55 ms | 280.73 | 467 MB | 0.19 s |
| 2 | 1.000 | 2.53 ms | 3.09 ms | 3.49 ms | 395.91 | 678 MB | 5.27 s |
| 4 | 1.000 | **1.80 ms** | **2.26 ms** | **2.43 ms** | **557.57** | 1.03 GB | 5.15 s |

Four workers cut p50 by **2.04x**, p99 by **1.87x**, and raise QPS by **1.99x**.
The grouped path uses 1.03 GB instead of the earlier all-resident 1.82 GB. Cold
start rises because each group is loaded and warmed separately.

## 10M results

| search workers | recall@10 | p50 | p95 | p99 | QPS | search RSS | cold start |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (sequential) | 0.996 | 4.56 ms | 5.38 ms | 6.42 ms | 220.2 | 3.79 GB | 0.29 s |
| 2 | 0.996 | 3.14 ms | 3.85 ms | 4.49 ms | 319.9 | 5.75 GB | 6.66 s |
| 4 | 0.996 | **2.86 ms** | **3.85 ms** | **4.98 ms** | **345.1** | 9.66 GB | 6.77 s |

The 10M result is the important one: the earlier all-resident four-worker run
was killed while loading all eight graph shards. The bounded path succeeds at
9.66 GB peak RSS under a 12 GB guard.

- **2 workers** are the safe 16 GB choice: 1.45x lower p50, 1.45x higher QPS,
  and 5.75 GB RSS.
- **4 workers** are the fast choice: 1.60x lower p50, 1.57x higher QPS, but
  9.66 GB RSS and only ~6 GB headroom.
- Eight resident shards remain out of reach on this host; the group size is the
  memory knob.

## Graph-index-only load

The full 10M graph snapshot spends most of its RSS on the decoded vector list,
not the graph. `MyceliumKV.load(path, load_vectors=False)` keeps the persisted
graph blob, keys, and payloads, and skips decoding vectors. The harness exposes
this as `--graph-index-only`.

This is a search-only load: `get()` and `nearest(keys=...)` raise, and a
non-empty WAL is refused rather than replayed without vectors.

With all eight 10M shards resident:

| mode | recall@10 | p50 | p95 | p99 | QPS | RSS | cold start |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 workers, single query | 0.996 | **2.48 ms** | 3.54 ms | 4.67 ms | **388.43** | 8.76 GB | 17.09 s |
| 8 workers, batch 100 | 0.996 | **1.69 ms** | 1.69 ms | 1.69 ms | **593.03** | 8.76 GB | 13.92 s |

For comparison, the sequential full-vector batch receipt
(`labs/data/stream_sift10m_graph_m12_batch.json`, one shard loaded at a time)
gives 0.996 recall, 1.77 ms p50, and 564.36 QPS at 3.87 GB RSS.

The index-only path beats the four-worker full-load path on both speed and
memory: 2.48 ms versus 2.86 ms p50 and 8.76 GB versus 9.66 GB. Batch fanout is
only a 1.05x QPS gain over the sequential full-vector batch, because FAISS
already parallelizes the query matrix; the single-query path is the larger win.

## Batch results

| search workers | batch p50 | batch QPS | latency basis |
| ---: | ---: | ---: | --- |
| 1 | **1.24 ms** | **809.66** | `sum_shard_batch_ms` |
| 8 | 1.52 ms | 658.03 | `parallel_sum_shard_batch_ms` |

The 1M batch result still favors sequential batch search. FAISS already uses
its own threads for a query matrix; adding one Python task per shard adds
contention. The 10M index-only batch result is 593.03 QPS versus 564.36 QPS
for the sequential full-vector batch at 3.87 GB RSS, a small gain that does not
justify the extra resident memory.
Forcing one FAISS thread per batch call (`OMP_NUM_THREADS=1`) gave 575.88 QPS,
slightly worse than the default 593.03, so the harness leaves FAISS threading
alone. Use `--batch-queries --search-workers 1` for the simple path, and
`--graph-index-only --search-workers 8` for single-query latency at 10M.

## Caveat

The 10M result is measured, not projected. The harness path keeps one group
resident; the product `ShardedDB` path from T235/T236 loads every shard at
open. A product default still needs a lane-level decision and a real deployment
memory budget. On a 16 GB host, use 2 full-load workers for the safest path, 4
full-load workers for more speed, or 8 index-only workers when search-only
semantics are acceptable. Index-only load is not a drop-in for reads that need
vectors.

## Tests

- `tests/test_stream_scale.py` checks that parallel search matches sequential
  recall, groups shards without keeping more than one group resident, records
  the parallel latency basis, and fails with `MemoryBudgetError` while loading
  when the RSS budget is exhausted.
- `tests/test_graph_index.py` checks `load_vectors=False` search parity and
  that vector reads fail closed.
- `python -m pytest -q` (1345 passed, 19 skipped).

## Receipts

- `labs/data/stream_sift1m_graph_m12_search1.json`
- `labs/data/stream_sift1m_graph_m12_search2.json`
- `labs/data/stream_sift1m_graph_m12_search4.json`
- `labs/data/stream_sift1m_graph_m12_search8.json`
- `labs/data/stream_sift1m_graph_m12_batch1.json`
- `labs/data/stream_sift1m_graph_m12_batch8.json`
- `labs/data/stream_sift10m_graph_m12_search1.json`
- `labs/data/stream_sift10m_graph_m12_search2.json`
- `labs/data/stream_sift10m_graph_m12_search4.json`
- `labs/data/stream_sift10m_graph_m12_batch.json`
- `labs/data/stream_sift10m_graph_m12_indexonly_search8.json`
- `labs/data/stream_sift10m_graph_m12_indexonly_batch8.json`
- `labs/data/stream_sift10m_graph_m12_indexonly_batch8_omp1.json`
