# T231: parallel shard fanout for graph search

Status: measured on true SIFT 1M. The 10M sequential receipt is measured; the
10M all-resident parallel path is rejected on a 16 GB host.

## Question

The graph lane searches eight shards one after another. On a four-core host,
one query uses one core while seven sit idle. Can a bounded thread pool search
the shards concurrently and cut single-query latency without changing results?

## Change

`experiments/stream_scale.py` adds `--search-workers N`.

- `N=1` keeps the existing sequential path. Shards are opened one at a time to
  keep the working set small.
- `N>1` opens every shard once, warms each index, then submits one shard search
  per query to a `ThreadPoolExecutor`. Results merge by `(distance, key)`, so
  the top-k is identical to the sequential path.
- The receipt records `search_workers` and a truthful latency basis:
  `parallel_sum_shard_ms` for single queries and
  `parallel_sum_shard_batch_ms` for batch queries.
- Batch search stays available, but parallel batch fanout is not the default:
  FAISS already parallelizes a batch call, and the extra pool contends with it.

The library `ShardedDB` API is unchanged; this is a harness-level experiment
until a 10M receipt justifies a product default.

## Setup

- True SIFT first 1,000,000 vectors, 100 queries, exact L2 truth.
- 8 compact key-hash shards, `graph`, `M=12`, `efConstruction=160`,
  `efSearch=256`, warmed indexes.
- 4 vCPU, 15 GB host.
- Same shard files for every row; `--resume` skipped the build.

## Single-query results

| search workers | recall@10 | p50 | p95 | p99 | QPS | search RSS |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (sequential) | 1.000 | 3.67 ms | 4.28 ms | 4.55 ms | 280.73 | 467 MB |
| 2 | 1.000 | 2.39 ms | 2.99 ms | 3.71 ms | 363.30 | 1.82 GB |
| 4 | 1.000 | **1.69 ms** | **2.29 ms** | **3.13 ms** | **482.34** | 1.82 GB |
| 8 | 1.000 | 1.92 ms | 2.56 ms | 3.65 ms | 436.40 | 1.82 GB |

Four workers are the best point on this host: **2.17x lower p50**, **1.45x
lower p99**, and **1.72x higher QPS** than sequential. Eight workers oversubscribe
four cores and give back some of the gain.

The memory cost is real: the parallel path keeps all shard indexes resident
(1.82 GB versus 467 MB at 1M). At 10M one shard search peaks at 3.79 GB; eight
resident shards exceed a 16 GB host. That is the parallel limit, not a tuning
detail.

## True SIFT 10M

The same eight-shard M12 layout was built from the full 10M corpus and searched
sequentially:

| search workers | recall@10 | p50 | p95 | p99 | QPS | search RSS | build wall |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 (sequential) | 0.996 | 4.56 ms | 5.38 ms | 6.42 ms | 220.2 | 3.79 GB | 2,153 s |

This matches the T229 M12 profile (0.996, 4.53 ms, 223 QPS). The 10M parallel
4-worker run did not produce a receipt: loading all eight graph shards exceeded
the 16 GB host and the process was killed. The 1M result shows the fanout idea
is sound, but a 10M product path needs bounded shard residency or process-level
sharding, not eight resident stores.

`_parallel_search_shards` now checks RSS after each shard load and raises
`MemoryBudgetError`, so a future 10M attempt fails with a bounded receipt
instead of a host OOM.

## Batch results

| search workers | batch p50 | batch QPS | latency basis |
| ---: | ---: | ---: | --- |
| 1 | **1.24 ms** | **809.66** | `sum_shard_batch_ms` |
| 8 | 1.52 ms | 658.03 | `parallel_sum_shard_batch_ms` |

Sequential batch search wins. FAISS already uses its own threads for a query
matrix; adding one Python task per shard adds contention. Use
`--batch-queries --search-workers 1` for throughput, and
`--search-workers 4` for single-query latency.

## Caveat

The 1M receipt is the parallel result. The 10M receipt is sequential only. The
1M graph is exact and the shard count matches the 10M layout, so the fanout
effect is representative of CPU work, but the 10M working set is not. The 10M
commands are:

```bash
python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --queries 100 --k 10 --shards 8 --index graph \
  --graph-m 12 --graph-ef-construction 160 --graph-ef-search 256 \
  --compact --warm-index --warmup --isolate-shards --workers 2 \
  --max-rss-mb 6000 --root /tmp/graph-m12-10m \
  --out labs/data/stream_sift10m_graph_m12_search1.json

python -m experiments.stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --queries 100 --k 10 --shards 8 --index graph \
  --graph-m 12 --graph-ef-construction 160 --graph-ef-search 256 \
  --compact --warm-index --warmup --isolate-shards --workers 2 \
  --resume --search-workers 4 --max-rss-mb 6000 \
  --root /tmp/graph-m12-10m \
  --out labs/data/stream_sift10m_graph_m12_search4.json
```

The second command is expected to fail with `memory_budget` on a 16 GB host.

## Tests

- `tests/test_stream_scale.py` checks that parallel search returns the same
  recall as sequential, records the parallel latency basis, and fails with
  `MemoryBudgetError` while loading shards when the RSS budget is exhausted.
- `python -m pytest -q tests/test_stream_scale.py` (18 passed).

## Receipts

- `labs/data/stream_sift1m_graph_m12_search1.json`
- `labs/data/stream_sift1m_graph_m12_search2.json`
- `labs/data/stream_sift1m_graph_m12_search4.json`
- `labs/data/stream_sift1m_graph_m12_search8.json`
- `labs/data/stream_sift1m_graph_m12_batch1.json`
- `labs/data/stream_sift1m_graph_m12_batch8.json`
- `labs/data/stream_sift10m_graph_m12_search1.json`
