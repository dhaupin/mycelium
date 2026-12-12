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

- Synthetic Gaussian data only. SIFT1M has 1M rows in this workspace; a 10M
  SIFT corpus and a durable host are still needed for the SIFT 10M gate.
- `flat` gives exact recall and a predictable memory bound. It is not a
  production SLO; 0.93 QPS at 1 s p50 is a baseline.
- Shards are built sequentially. Peak memory is bounded, but wall time is the
  sum of the eight worker builds.
- The 24-hour soak remains S5.

## Reproduce

```bash
python -m pip install mycelium-db-native==0.2.0

MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 128 --queries 100 \
  --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 6000 --isolate-shards --resume \
  --root labs/data/stream-10m --out labs/data/stream_10m.json
```

The `labs/data/stream-10m/` directory is gitignored. Validate the receipt with:

```bash
python experiments/scale_contract.py validate labs/data/stream_10m.json
```
