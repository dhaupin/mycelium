---
permalink: graph
layout: default
title: "Optional graph lane"
description: "HNSW graph search is an optional accelerator in Mycelium; the default auto index stays flat or IVF."
---

# Optional graph lane

Mycelium's default index is `auto`, which stays flat for small stores and uses
IVF lanes for larger ones. A graph lane is available as an optional accelerator
for read-heavy collections where query latency matters more than snapshot
bytes.

The graph lane wraps an HNSW graph from `faiss-cpu` (`faiss-cpu>=1.8` in the
`graph` extra). The base install does not import or require faiss:

```bash
pip install "mycelium-db[graph]"
```

```python
from mycelium import MyceliumDB

db = MyceliumDB(
    "vectors.myc",
    dim=128,
    index="graph",
    m=16,
    ef_construction=200,
    ef_search=256,
)
```

`m`, `ef_construction`, and `ef_search` are stored in the snapshot. A reopened
read-only database restores the serialized graph and does not rebuild it.

## What is persisted

The graph lane writes the FAISS index blob as `idx_index_blob` alongside the
usual `MYCS` snapshot metadata. The store still keeps the exact vectors for
reads, reranking, export, and recovery. This means a graph snapshot is larger
than the equivalent IVF snapshot; choose the graph lane when the latency gain
is worth the bytes.

`persist_q8` is an IVF-only option. Set `persist_q8=False` on an IVF database
to omit `q8` and `q8_scale`. The next open rebuilds the scan state from decoded
vectors, so the first search is slower. The default is `True`.

## Batch queries

`MyceliumDB.search_batch(vectors, k=...)` and
`MyceliumKV.nearest_batch(vectors, k=...)` share one warmed index across a
query batch. The graph lane passes the batch to FAISS in one call; the IVF
lanes keep their per-query path.

```python
rows = db.search_batch([query_a, query_b], k=10)
```

The streaming harness exposes the same path:

```bash
python -m experiments.stream_scale ... --batch-queries
```

## Bounded parallel shard fanout

A single query still walks every shard. `--search-workers N` loads a group of
`N` shards, warms their indexes, searches them concurrently, releases the group,
then loads the next group:

```bash
python -m experiments.stream_scale ... --search-workers 4
```

On true SIFT 1M, 8 compact graph shards, `M=12`, 100 queries, four workers cut
p50 from 3.67 ms to 1.80 ms, p99 from 4.55 ms to 2.43 ms, and raised QPS from
280.73 to 557.57. RSS is 1.03 GB instead of the earlier all-resident 1.82 GB.

On true SIFT 10M, the same four workers give 0.996 recall, 2.86 ms p50, 4.98 ms
p99, and 345.1 QPS at 9.66 GB RSS. Two workers give 3.14 ms p50 and 319.9 QPS
at 5.75 GB, which is the safer choice on a 16 GB host. Sequential is 4.56 ms
p50 and 220.2 QPS at 3.79 GB.

For search-only fanout, `--graph-index-only --search-workers 8` uses
`MyceliumKV.load(path, load_vectors=False)`. It keeps the persisted graph blob,
keys, and payloads and skips the decoded vector list. With all eight shards
resident, the 10M set fits in 8.76 GB and gives 2.48 ms p50 and 388.43 QPS;
`--batch-queries` gives 1.69 ms and 593.03 QPS. `get()` and
`nearest(keys=...)` raise in this mode, and a non-empty WAL is refused. The
product shard handles expose the same graph-only load:
`ShardedDB(..., readonly=True, load_vectors=False, search_workers=8)` and
`VectorShardedDB.open(..., readonly=True, load_vectors=False)`. For a large
full-vector shard set, `ShardedSearch` keeps only `resident_shards` shards
decoded at once; see [SHARDING.md](/mycelium/sharding) and
`labs/reports/T240_BOUNDED_PRODUCT.md`.

Keep `--batch-queries` sequential: FAISS already parallelizes a query matrix.
On true SIFT 1M, sequential batch search measured 1.24 ms and 809.66 QPS;
eight parallel batch workers measured 1.52 ms and 658.03 QPS. See
`labs/reports/T234_PARALLEL_FANOUT.md`.

## Measured 10M lane

True SIFT 10M, 8 compact shards, 100 queries, `M=16`, `efConstruction=200`,
`efSearch=256`:

| metric | graph | q8 IVF (nlist 256, nprobe 40) |
| --- | ---: | ---: |
| recall@10 | 0.998 | 0.990 |
| p50 | 5.37 ms | 35.35 ms |
| p99 | 7.74 ms | 45.27 ms |
| QPS | 187.17 | 27.76 |
| search RSS | 4.01 GB | 3.39 GB |
| index bytes | 4.11 GB | 2.84 GB |
| build wall | 2,446 s | 573 s |

With `--batch-queries` the graph lane measures 2.01 ms per query and 498.52
QPS on the same shards. Batch percentiles are amortized over the query batch.

### Graph profiles

The graph lane has three measured profiles on true SIFT 10M, 8 compact shards,
100 queries, `efSearch=256`:

| profile | M | efConstruction | recall@10 | p50 | p99 | QPS | batch p50 | batch QPS | RSS | index bytes | build wall |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| throughput | 8 | 128 | 0.978 | 3.63 ms | 5.01 ms | 276.35 | 1.25 ms | 803.00 | 3.69 GB | 3.76 GB | 1,534 s |
| balanced | 12 | 160 | 0.996 | 4.53 ms | 6.24 ms | 223.21 | 1.77 ms | 564.36 | 3.89 GB | 3.95 GB | 1,969 s |
| quality | 16 | 200 | 0.998 | 5.37 ms | 7.74 ms | 187.17 | 2.01 ms | 498.52 | 4.01 GB | 4.11 GB | 2,446 s |

The throughput profile is **1.48x faster at p50**, **1.48x higher QPS**, and
**1.59x faster to build** than quality. Its index is only 8.6% smaller because
the exact vectors dominate the snapshot. It gives up 0.020 recall.

The balanced profile gives up only 0.002 recall for **1.18x lower p50**,
**1.24x lower p99**, **1.19x higher QPS**, and a **1.24x faster build**. Its
index is 3.8% smaller. It is the best measured tradeoff when the recall floor is
0.995; it does not change the package default.

Raising `efSearch` on the M=8 graph recovers recall but loses the latency
advantage: efSearch 384 is 0.984 at 5.15 ms, efSearch 512 is 0.990 at 6.54 ms.

A larger IVF profile is the cheaper alternative: `nlist=1024, nprobe=80`
keeps 0.990 recall at 24.62 ms p50, 34.52 ms p99, and 39.14 QPS with 2.90 GB
of index bytes and a 626 s build wall.

## When not to use it

- The base package must stay dependency-light.
- A write-heavy collection rebuilds the graph after a dirty reopen.
- Snapshot size is the binding constraint.
- A platform has no `faiss-cpu` wheel; the IVF lanes remain available.

The graph lane is not the default. Promotion requires a measured recall,
latency, memory, and recovery receipt on the target corpus.
