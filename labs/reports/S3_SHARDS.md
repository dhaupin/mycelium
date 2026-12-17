# S3 shard fanout slice

Date: 2026-12-12. Scope: a bounded slice of the 10M shard/fanout gate. It is
not a 10M claim.

> **Update 2026-12-16:** S3_STREAM.md records the later streaming loader and the
> MYCS4 vector-routed fanout. True SIFT 10M was later measured on a 4-core
> sandbox (T211/T226/T229); a durable-host repeat remains open, and the T228
> 24-hour run is in progress. The 200k key-hash numbers and limits below are the
> 2026-12-12 slice.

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

At this slice, `mycelium/vector_shard.py` already routed by vector. The missing
pieces were a `MYCS4` shard exporter and a fanout reader that used its section
directory; `S3_STREAM.md` records the later implementation.

## 10M readiness

The same command accepts `--count 10000000` with a synthetic corpus, but the
loader materializes the corpus and the key-hash builder holds every vector. That
needs roughly 20 GB before index arrays on this host. At this slice, the 10M run
needed a streaming corpus loader and a durable host; do not run it in this
sandbox. `S3_STREAM.md` adds the streaming loader, T211/T226/T229 later measured
true SIFT 10M on a 4-core sandbox, and a durable-host repeat remains open. The
measured 200k slice is the evidence that the harness, receipt, and fanout path
work.

## Reproduce

```bash
python3 experiments/scale_shards.py \
  --corpus sift1m --count 200000 --dim 128 --queries 100 \
  --index e8ivf --nprobe 8 \
  --root /tmp/s3-sift --out labs/data/s3_shards.json
```
