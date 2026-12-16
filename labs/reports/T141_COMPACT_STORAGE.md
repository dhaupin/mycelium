# T141/T144/T143/T142: compact storage, chunked build, adaptive search, COW replicas

Date: 2026-12-13

## T141 compact index storage

The 1M SIFT snapshot was storing source `float32` vectors as `float64` after
reload, and E8 IVF coordinates as `int32` even though the observed SIFT range
was `-12..15`.

Changes:

- `MyceliumKV` preserves the input vector dtype (`float32` or `float64`).
- Compact snapshots record `vector_dtype`; load casts decoded vectors to it.
- E8 IVF codes choose the smallest safe integer dtype (`int8`, `int16`,
  `int32`, or `int64`) and promote automatically if a later chunk exceeds the
  current width. No clipping is introduced.
- Index state keeps the stored code dtype across save/load.

Measured on 1M SIFT1M:

| Metric | Before | After |
| --- | ---: | ---: |
| Steady RSS after reopen | 2,628.6 MB | **1,406.1 MB** |
| Snapshot | 243,473,407 B | **223,947,557 B** |
| Build peak RSS | 7,820.3 MB | 6,962.5 MB |
| Code dtype | int32 | **int8** |
| Vector dtype | float64 | **float32** |

Search quality was unchanged: recall@10 0.971, direct p50/p99 3.43/5.20 ms.

## T144 chunked build

The build peak was dominated by full-corpus receipts and a full float64 matrix.
The index is now fit on a 10k sample and added in 100k chunks; saturation and
reconstruction receipts are computed in 50k chunks.

Measured on 1M SIFT1M:

- Build peak: **4,610.1 MB** (from 7,820.3 MB)
- Warm time: 50.3 s
- Snapshot: 224,017,538 B
- Direct search: p50 3.087 ms, p99 4.369 ms, 318.1 QPS, recall@10 0.973

## T143 adaptive nprobe and batch search

`E8IVFPQIndex` and `D4IVFPQIndex` accept `adaptive_nprobe` and
`adaptive_extra`. When the next centroid is close to the nearest centroid,
the query probes extra cells. The default remains fixed nprobe; the option is
opt-in.

1M SIFT, 200 queries, candidates=150:

| Policy | Recall@10 | p50 | p99 | QPS |
| --- | ---: | ---: | ---: | ---: |
| fixed nprobe=4 | 0.969 | 2.916 ms | 4.255 ms | 336.4 |
| adaptive 1.4 | **0.985** | 3.246 ms | 5.252 ms | 289.6 |

`MyceliumDB.search_batch()` and
`POST /v1/collections/{name}/search-batch` share the warmed index. Batch
preserves per-query latency; it removes repeated API setup, not scan work.

## T142 copy-on-write replicas

`HttpReplicaCluster(preload=True, warm_index=True)` shares one warmed 1M
database across forked workers.

- Four worker PSS: 331.9 / 331.8 / 331.8 / 331.8 MB, **1,327.4 MB total**
- After queries: **1,388.5 MB total**
- Query path: p50 27.79 ms, p95 32.92 ms, 35.1 QPS with the Python scan fallback

A forked child must not use the parent's native Rayon pool; it can hang on the
first search. Workers now disable native by default and fall back to the Python
scan. `native_in_workers=True` / `serve-http --native-in-workers` keeps native
enabled for platforms where the caller has verified it is safe, at the cost of
the fork-safety guarantee.

## T145 snapshot layout

`persist_index=False` omits the saved index arrays. The reader rebuilds them
from the compact codes on first search. On 1M SIFT the snapshot drops from
224,017,542 B to **178,458,758 B** (-20.3%) at the cost of a warm build.
`snapshot_compresslevel` accepts 0-9; the default remains 6.

## T139 bounded durability

`experiments/durability_drill.py` copies a flushed 1M snapshot, writes through
a child, kills it with SIGKILL, reopens writable, verifies, searches, and runs a
read-only reader.

Three cycles on 1M SIFT:

| Cycle | Count | verify | reader |
| --- | ---: | --- | --- |
| 0 | 1,000,045 | true | 0 |
| 1 | 1,000,041 | true | 0 |
| 2 | 1,000,033 | true | 0 |

The 24-hour gate run is tracked by T228 on the chained GitHub workflow; the
bounded drill does not replace it.

## Reproduce

```bash
python -m experiments.durability_drill \
  --path /tmp/sift1m.db --cycles 3 --crash-after 2.0

python -m experiments.query_slo \
  --path /tmp/sift1m.db \
  --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --queries 200 --requests 200 --concurrency 4
```
