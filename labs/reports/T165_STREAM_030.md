# T165: 0.3.0 100k and 10M streaming confirmations

Date: 2026-12-14. Scope: one 4-core x86_64 sandbox. These are regression
confirmations of the existing streaming path on `0.3.0`, not new scale claims.
The 10M corpus is synthetic Gaussian; true SIFT 10M was later measured in
T211/T213/T216/T226/T229, and the T228 24-hour soak is in progress.

## Results

### 100k SIFT subset

First 100,000 SIFT1M vectors, 128D, 4 key-hash shards, `e8ivf`, `nprobe=8`,
compact, warm index, 100 queries. Latency is the sum of per-shard search time.

| Metric | Value |
| --- | ---: |
| recall@10 | **0.9950** |
| p50 / p95 / p99 | 2.3866 / 2.8294 / 3.9196 ms |
| QPS | 356.53 |
| Peak RSS | 318.3 MB |
| Build | 10.440 s |
| Index warm | 4.512 s |
| Snapshot | 22,536,082 B |

### 10M synthetic

10,000,000 synthetic Gaussian vectors, 128D, 8 key-hash shards, `flat`,
compact, 100 queries, native `mycelium-db-native==0.3.0`.

| Metric | Value |
| --- | ---: |
| recall@10 | **0.9940** |
| p50 / p95 / p99 | 1005.6494 / 1015.6162 / 1098.0396 ms |
| QPS | 0.92 |
| Peak RSS | 3,971.9 MB |
| Shell-guard peak | 4.07 GB |
| Build | 845.729 s (14.1 min) |
| Exact truth | 56.449 s |
| Snapshot | 1,849,228,840 B |
| Failures | none |

Against the 0.2.0 10M receipt, recall and p50 are unchanged within noise; p99
improved from 1134.99 ms to 1098.04 ms and peak RSS fell from 4609.2 MB to
3971.9 MB. Build time is 13 s longer. The snapshot is within 2.4 KB.

| Run | recall@10 | p50 ms | p99 ms | QPS | peak RSS MB | build s | snapshot B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.2.0 | 0.9940 | 1005.30 | 1134.99 | 0.93 | 4609.2 | 832.693 | 1,849,226,469 |
| 0.3.0 | 0.9940 | 1005.65 | 1098.04 | 0.92 | 3971.9 | 845.729 | 1,849,228,840 |

## Memory controls

- The 100k run used `--max-rss-mb 3000` and a 4 GB process-tree shell guard.
- The 10M run used `--isolate-shards` (one subprocess per shard),
  `--max-rss-mb 6000`, `--resume`, and an 8 GB process-tree shell guard.
- Both temporary shard trees were written under `/tmp`, not the repository.
- The 10M shard tree was removed after the receipt was validated. Workspace
  disk stayed at 60 GB free on the overlay and the run did not approach the
  15 GB RAM limit.

## Reproduce

```bash
MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus sift1m --data-dir /workspace/data/sift-128-euclidean.hdf5 \
  --count 100000 --queries 100 --shards 4 --index e8ivf --nprobe 8 \
  --batch 5000 --compact --warm-index --max-rss-mb 3000 \
  --root /tmp/stream-sift100k-030 --out labs/data/stream_100k_030.json

MYCELIUM_NATIVE=on python -m experiments.stream_scale \
  --corpus synthetic --count 10000000 --dim 128 --queries 100 \
  --shards 8 --index flat --batch 5000 --compact \
  --max-rss-mb 6000 --isolate-shards --resume \
  --root /tmp/stream-10m-030 --out labs/data/stream_10m_030.json
```

Validate both:

```bash
python experiments/scale_contract.py validate labs/data/stream_100k_030.json
python experiments/scale_contract.py validate labs/data/stream_10m_030.json
```

## Limits

- The 10M run is synthetic, `flat`, and single-host. It is a bounded streaming
  and memory result, not the SIFT 10M gate.
- Latency is the sum of per-shard search times while one shard is loaded at a
  time. It is not a concurrent fanout number.
- Later true SIFT 10M runs are in `T211_SIFT_10M.md`, `T213_STABILITY.md`,
  `T216_Q8_CACHE.md`, `T226_GRAPH_BATCH.md`, and `T229_GRAPH_PROFILES.md`.
- A durable-host repeat remains open; the T228 24-hour soak is in progress.
