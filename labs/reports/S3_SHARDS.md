# S3 shard fanout slice

Date: 2026-12-12. Scope: a bounded slice of the 10M shard/fanout gate. It is
not a 10M claim.

## Setup

- Corpus: SIFT1M, first 200,000 base vectors, 128 dimensions, 100 queries,
  exact ground truth recomputed on the subset.
- Layout: key-hash `ShardedDB`, 4 shards, `e8ivf`, `nprobe=8`, `compact=True`.
- Export: one `MYCS3` per shard plus a top-level shard manifest.
- Host: the development sandbox, 15 GB RAM, 4 cores.

## Result

| Metric | Value |
| --- | --- |
| Vectors | 200,000 |
| Shard distribution | 50,150 / 49,671 / 50,083 / 50,096 |
| Build | 226.98 s |
| Export | 43.82 s |
| First-query warmup | 43.90 s |
| Recall@10 | 1.0000 |
| p50 / p95 / p99 | 17.32 / 19.38 / 20.06 ms |
| QPS | 58.91 |
| RSS | 2,122 MB |
| Snapshot bytes | 36,888,927 |
| Range bytes per query | 36,888,927 |
| Range fraction | 1.0000 |

The receipt is `labs/data/s3_shards.json`.

## What the bytes mean

Key-hash sharding probes every shard, and `MYCS3` packs keys and payloads into
the manifest. A query therefore reads the header, manifest, codes, and checksum
of every shard: the range floor equals the full snapshot. This is a negative
result for bytes per query, not a defect in the reader.

A lower bytes-per-query needs both:

1. vector-aware routing so a query probes fewer shards, and
2. `MYCS4` shard export so a shard read can skip unrelated sections.

`mycelium/vector_shard.py` already routes by vector. The missing piece is a
`MYCS4` shard exporter and a fanout reader that uses its section directory.
That is the next S3 slice.

## 10M readiness

The same command accepts `--count 10000000` with a synthetic corpus, but the
current loader materializes the corpus and the key-hash builder holds every
vector. That needs roughly 20 GB before index arrays on this host. The 10M run
must use a streaming corpus loader and a durable host; do not run it in this
sandbox. The measured 200k slice is the evidence that the harness, receipt, and
fanout path work.

## Reproduce

```bash
python3 experiments/scale_shards.py \
  --corpus sift1m --count 200000 --dim 128 --queries 100 \
  --index e8ivf --nprobe 8 \
  --root /tmp/s3-sift --out labs/data/s3_shards.json
```
