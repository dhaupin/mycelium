# T240 - Bounded product shard search

## Problem

`ShardedDB` opens and decodes every shard at construction. On true SIFT 1M
that is acceptable: 1.87 GB RSS with vectors. On true SIFT 10M, the full-vector
product handle exceeded the 15 GB test host before the first query. The
index-only handle fit at 8.76 GB, but still held all eight graph blobs.

## Design

`mycelium.store.sharding.ShardedSearch` is a read-only bounded handle:

- reads and structurally validates the shard manifest at open;
- loads at most `resident_shards` shards at once;
- fans a query batch out to each resident group with `search_workers`;
- merges each query by `(distance, key)`;
- unloads the group before loading the next one;
- checks SHA-256, count, dimension, codec, lane visibility, and key routing
  whenever a shard loads;
- exposes `search()`, `search_batch()`, `get()`, `verify()`, `stats()`, and
  `close()`.

The class is read-only. It never rewrites a shard or manifest. SHA-256
verification is on by default; `verify_checksums=False` is an explicit opt-out.
`search.last_timing` separates group load from search time and
`search.last_total_query_ms` holds per-query search latency.

## Build

True SIFT 10M, 8 compact graph shards, `M=12`, `efConstruction=160`,
`efSearch=256`, two isolated build workers. Each shard holds
1,249,394-1,250,573 records and about 494 MB.

Build wall: 2,047.57 s (34.1 min). Peak build RSS: 3.94 GB. The build receipt
validates as `mycelium-scale-run@1`: `labs/data/product_fanout_sift10m_build.json`.

## Results

All rows are true SIFT 10M, 100 queries, `k=10`, `efSearch=256`, 0.996
recall@10. Load is the sum of group loads; p50/p95/p99 are per-query search
time, excluding load.

| Handle | Resident | Workers | RSS | Load | p50 | p95 | p99 | QPS |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| bounded index-only | 4 | 4 | 5.20 GB | 43.5 s | 2.18 ms | 2.79 ms | 3.03 ms | 448 |
| bounded vectors | 2 | 2 | 5.93 GB | 159.6 s | 2.87 ms | 3.28 ms | 4.13 ms | 352 |
| bounded vectors | 3 | 3 | 7.85 GB | 163.1 s | 2.60 ms | 3.14 ms | 3.45 ms | 385 |
| bounded vectors | 4 | 4 | 9.79 GB | 181.5 s | 2.17 ms | 2.92 ms | 4.13 ms | 446 |
| all-loaded index-only (T236) | 8 | 4 | 8.76 GB | 62.9 s | 2.68 ms | 3.09 ms | 3.39 ms | 375 |
| all-loaded vectors | 8 | 4 | did not fit | - | - | - | - | - |

The 1M product baseline is 2.13 ms p50 / 477 QPS at 1.87 GB with vectors and
2.14 ms p50 / 474 QPS at 0.95 GB index-only. Bounded 10M `resident_shards=4`
therefore reaches near-1M latency at 10x the vectors and 9.79 GB.

`resident_shards=4` is the throughput choice: 2.17 ms p50, 2.92 ms p95, and
446 QPS. `resident_shards=3` gives 2.60 ms p50 / 385 QPS at 7.85 GB;
`resident_shards=2` is the low-memory option at 5.93 GB and 352 QPS. The
difference between r3 and r4 is small enough that r3 is a reasonable default
on an 8-10 GB budget, while r4 is better when 10 GB is available.

Index-only bounded search uses 5.20 GB instead of 8.76 GB and reaches 448 QPS,
slightly faster than the all-loaded index-only handle. The index-only path is
for search-only readers; `get()` and vector reads are unavailable.

## Security and stability

- A tampered shard fails before decode with `shard checksum mismatch`.
- A shard count, dimension, codec, lane visibility, or key-routing mismatch
  fails at group load.
- A failed group load clears already-loaded stores before propagating.
- The manifest is structurally validated at open, but file checksums are lazy:
  opening a 10M directory does not read 4 GB of shards.
- The handle is read-only. It does not repair WALs or rewrite snapshots.

## Limits

- Every `search_batch()` reloads its groups. The first query in a batch pays
  the group load; repeated small batches pay it repeatedly. Use one batch per
  query set, or `verify_checksums=False` when the directory is already trusted.
- `resident_shards=4` is the practical ceiling on this 15 GB host. The
  all-loaded full-vector handle remains unsupported at 10M.
- The count in `stats()` comes from the manifest until a shard loads; `verify()`
  reads every shard and returns the measured count.
- This is a search handle, not an online writable database.

## Reproduce

```bash
python -m experiments.product_fanout \
  --root /tmp/product-sift10m \
  --corpus sift10m \
  --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 10000000 --queries 100 --k 10 \
  --workers 1,2,3 --ef-search 256 --warmup \
  --resident-shards 3 \
  --max-rss-mb 12000 \
  --out labs/data/product_fanout_sift10m_bounded_vectors_r3.json
```

Receipts:

- `labs/data/product_fanout_sift10m_bounded_index_only.json`
- `labs/data/product_fanout_sift10m_bounded_vectors_r2.json`
- `labs/data/product_fanout_sift10m_bounded_vectors_r3.json`
- `labs/data/product_fanout_sift10m_bounded_vectors_r4.json`
- `labs/data/product_fanout_sift10m_build.json`

Tests: `tests/test_sharded_search.py`, `tests/test_product_fanout.py`.
