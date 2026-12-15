# T190: vector-shard batching, compact reopen, and streaming build

Date: 2026-12-15
Branch: `perf/engine-pass`
Scope: first 10M-shaped vector-shard slice. No default-lane change.

## What changed

- `VectorShardedDB.put_many()` groups a batch by routed shard, writes one
  `MyceliumKV.put_many()` frame per shard, keeps the last value for duplicate
  keys, and deletes a key from its old shard when its vector moves.
- `VectorShardedDB.open()` trusts the recorded shard assignment instead of
  re-routing every decoded vector. Compact snapshots store decoded vectors, and
  a decoded vector can cross a routing boundary; the manifest and per-shard
  SHA-256 remain the integrity checks. Duplicate keys across shards still fail
  closed.
- `experiments/vector_stream_scale.py` trains a routing spec on a bounded
  sample, writes the corpus in blocks, builds one shard at a time, searches the
  routed shards, exports per-shard MYCS4, and emits a validated
  `mycelium-scale-run@1` receipt.

## 1M result

Synthetic clustered corpus, 128 centers, 64D, 8 shards, flat per-shard index,
`nprobe=1`, compact, warm index:

| Metric | Value |
| --- | ---: |
| Recall@10 during build | 1.000 |
| Recall@10 after reopen | 0.949 |
| p50 / p99 | 11.3 ms / 68.9 ms |
| QPS | 82.6 |
| Build | 87.1 s |
| Peak RSS | 2,568.7 MB |
| MYCS4 snapshot | 118.9 MB |
| First-query range bytes | 20.4 MB (17.1% of the snapshot) |
| Warm range bytes | 18.3 MB |

The writable build path reranks the original rows. A compact reopen searches
the decoded codes, so recall settles at 0.949 even when every shard is probed;
that is a compact-codec ceiling, not a routing loss. The routing itself is
exact: `nprobe=1` reaches the same 0.949 as `nprobe=8` while reading one shard.

A non-compact control (`--no-compact`, no portable export) keeps the exact
rows: 1.000 recall after reopen, p50 10.15 ms, 94.4 QPS, 1,971.6 MB peak RSS,
and a 322 MB local store. The exact mode is the choice when recall matters more
than the 2.7x larger snapshot; compact mode is the bounded-storage default.

## nprobe sweep

The same reopened 1M store and MYCS4 export, 100 aligned queries:

| nprobe | Recall@10 | p50 ms | p99 ms | QPS | Cold bytes | Warm bytes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 0.949 | 10.2 | 50.6 | 95.8 | 20.4 MB | 18.3 MB |
| 2 | 0.949 | 18.7 | 23.5 | 55.9 | 38.6 MB | 18.9 MB |
| 3 | 0.949 | 26.4 | 48.9 | 37.3 | 57.5 MB | 1.3 KB |
| 4 | 0.949 | 34.2 | 44.4 | 28.6 | 71.9 MB | 9.5 MB |
| 6 | 0.949 | 47.8 | 54.4 | 21.0 | 85.1 MB | 6.5 MB |
| 8 | 0.949 | 51.2 | 57.9 | 19.4 | 93.0 MB | 3.4 KB |

Cold is the first query after opening the range reader; warm is the next query
after the probed code sections are cached. `nprobe=1` is the Pareto choice.
Receipt: `labs/data/vector_stream_1m.json` and `labs/data/vector_stream_1m_sweep.json`.

## 10M command

The runner is bounded-memory by construction, but this sandbox did not run the
10M build. Use a durable host:

```bash
python -m experiments.vector_stream_scale \
  --corpus clustered --count 10000000 --dim 64 --queries 100 \
  --shards 32 --index flat --nprobe 2 --train-sample 200000 \
  --batch 10000 --compact --warm-index --max-rss-mb 12000 \
  --root /data/vector-10m --portable /data/vector-10m-portable \
  --out labs/data/vector_stream_10m.json
```

## Tests

`tests/test_vector_shard.py` covers grouped `put_many`, key movement, duplicate
keys, and compact reopen. `tests/test_vector_stream_scale.py` covers deterministic
blocks and a valid small receipt.
