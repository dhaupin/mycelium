# S3c: 10M streaming build with the native wheel

Date: 2026-12-12. Scope: a practical 10M-vector build on the 4-core runtime,
using the published `mycelium-db-native==0.2.0` wheel. The corpus is synthetic
Gaussian 128D; this is a build and memory result, not a SIFT1M 10M claim.

## Result

| Metric | Value |
| --- | ---: |
| Vectors | 10,000,000 |
| Shards | 8 key-hash shards |
| Index | `flat` |
| Recall@10 | 0.9940 |
| p50 / p95 / p99 | 1005.3 / 1012.8 / 1132.9 ms |
| QPS | 0.93 |
| Peak RSS during search | 4,609 MB |
| Snapshot | 1,849,226,469 bytes (185 B/vector) |
| Sum of shard builds | 832.7 s (13.9 min) |
| Worker peak RSS | about 1.4 GB per 1.25M shard |
| Queries | 100 |
| Receipt | `labs/data/stream_10m.json` |

Latency is the sum of the per-shard search times for a query while one shard is
loaded at a time. It is not a multi-threaded fanout number. The 8-shard layout
keeps the search working set to one 1.25M-vector shard.

## 0.3.0 confirmation

The same run was repeated on `0.3.0` with native `mycelium-db-native==0.3.0`
under a 6 GB runner cap and an 8 GB process-tree guard:

| Metric | 0.2.0 | 0.3.0 |
| --- | ---: | ---: |
| recall@10 | 0.9940 | **0.9940** |
| p50 / p99 | 1005.30 / 1134.99 ms | 1005.65 / **1098.04 ms** |
| QPS | 0.93 | 0.92 |
| Peak RSS | 4,609.2 MB | **3,971.9 MB** |
| Build | 832.693 s | 845.729 s |
| Snapshot | 1,849,226,469 B | 1,849,228,840 B |

There is no material regression. The 0.3.0 receipt is
`labs/data/stream_10m_030.json`; the combined 100k/10M note is
`T165_STREAM_030.md`.

## Why the native wheel

The pure-Python compact codec is the build bottleneck. A matched 20k synthetic
run, 4 shards, compact, 20 queries:

| Path | Build | p50 | QPS |
| --- | ---: | ---: | ---: |
| `MYCELIUM_NATIVE=off` | 22.739 s | 3.20 ms | 209.8 |
| `MYCELIUM_NATIVE=on` | 1.387 s | 2.07 ms | 356.5 |

The native build is 16.4x faster at the same recall (0.995). Extrapolating the
pure-Python 20k rate to 10M gives roughly 3.2 hours; the measured native shard
sum is 832.7 s. Search gains less because flat scan and the Python shard/fanout
loop remain.

## Memory and resume

A single process accumulated RSS across shards: with 8 shards it reached
8,608 MB during shard 1 and hit the 4,000 MB budget. The runner now supports:

- `--isolate-shards`: each shard is built in its own subprocess, so the
  allocator state is released when the worker exits. The parent stays at about
  63 MB and each worker peaks near 1.4 GB.
- `--resume`: each completed shard writes `shard-NNN.done`; a restart skips it,
  removes a partial `.myc`/`.wal`/`.lock`, and continues. `build_meta.json`
  preserves the compact codec metadata.
- `build_s` in the receipt is the sum of shard build times, so a resumed run
  does not report a near-zero build. `build_wall_s` records the current
  invocation's wall time.

The final receipt was produced after the build and a resumed search pass. That
is why `build_wall_s` is 0.001 s while `build_s` is 832.693 s.

## Limits

- Synthetic Gaussian data only. True SIFT 10M was later measured on a 4-core,
  15.6 GB sandbox (`T211_SIFT_10M.md`, `T226_GRAPH_BATCH.md`,
  `T229_GRAPH_PROFILES.md`); a durable-host repeat remains open.
- `flat` gives exact recall and a predictable memory bound. It is not a
  production SLO; 0.93 QPS at 1 s p50 is a baseline.
- Shards are built sequentially. Peak memory is bounded, but wall time is the
  sum of the eight worker builds.
- The 24-hour soak gate is T228 (in progress).

## Reproduce

```bash
python -m pip install mycelium-db-native==0.3.0

MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 128 --queries 100 \
  --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 6000 --isolate-shards --resume \
  --root /tmp/stream-10m-030 --out labs/data/stream_10m_030.json
```

The shard root is temporary; only the receipt is committed. Validate it with:

```bash
python experiments/scale_contract.py validate labs/data/stream_10m_030.json
```
