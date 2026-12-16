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

The graph lane wraps an HNSW graph from `faiss-cpu`. The base install does not
import or require faiss:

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
to omit `q8` and `q8_scale`; the next open decodes the compact codes on first
search. The default is `True`.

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
