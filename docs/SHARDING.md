---
permalink: sharding
layout: default
title: "Sharding contract (T37)"
description: "The first shard design is local and simple: route by a stable key hash, keep one normal MyceliumKV per shard, fan out a query, and merge top-k."
---

# Sharding contract (T37)

The first shard design is local and simple: route by a stable key hash, keep one
normal `MyceliumKV` per shard, fan out a query, and merge top-k.

## What is a shard?

A **storage shard** owns a subset of document keys.

```text
shard = int(sha256(key)[:8], "big") % shard_count
```

That is:

- deterministic across processes and languages
- independent of Python's randomized `hash()`
- stable while `shard_count` is unchanged

A **search partition** inside an index (an IVF cell, graph neighborhood, etc.)
is not a storage shard. Vector-aware sharding creates storage shards by vector
space; it is a separate layout documented in
[VECTOR_SHARDS.md](/mycelium/vector-shards).

## Collections are not shards

A sidecar collection (T72) is a namespace inside one process: one store file,
one dimension, one index, and no key fanout. A search never crosses
collections. A shard is a key-hashed subset of one collection's keys, with a
manifest and a cross-shard merge. Do not use a collection as a shard, and do
not use a shard as a collection.

## Layout

```text
db/
  manifest.json
  shard-000.myc
  shard-001.myc
  ...
```

`manifest.json` carries:

- the manifest schema (`mycelium-shard-manifest@1`) and a `ShardSpec`
  (`mycelium-shard@1`) with `dim`, `shards`, and `key_hash`
- the `ShardSpec` hash
- storage options, including `lane_visibility`
- per-shard id, file name, count, and SHA-256

Each shard is a normal `MyceliumKV` snapshot with its own WAL. One
`<root>.lock` sidecar beside the directory holds an exclusive writer lock or
shared reader locks, the same contract as `MyceliumDB`'s `<db>.lock`. Close a
handle, or use `with ShardedDB(...)`, to release it. Read-only opens load shards
with `repair_wal=False`, so a reader never truncates a shard WAL.

## Operations

- `put` / `get` / `delete` route to one shard by key.
- `put_many` groups by shard and writes each group once.
- `search` asks every shard for `k`, merges by distance, returns top-k with the
  shard id. `search_workers=N` fans out to N shards at once; the default is 1.
  Results are still sorted by `(distance, key)`, so the merge is deterministic.
- `search_batch(queries, k=10, search_workers=None, batch_queries=False)`
  returns one top-k list per query in input order. The default calls `search`
  per query; `batch_queries=True` sends the whole list to each shard's
  `nearest_batch`, then merges each query by `(distance, key)`. This is the
  product-level counterpart to `ShardedSearch.search_batch`.
- `count(where=None, *, prefix=None, after=None, before=None)` counts across
  shards, applying the same key bounds and payload filter as `MyceliumDB`.
- `flush` writes only changed shards to new files: `shard-000.myc` on first
  create, then `shard-000.g<token>.myc` on later changes. It writes
  `manifest.json` atomically as the commit point, then removes the old
  generation files and WALs. Unchanged shards keep their file. A failure or
  crash before the manifest replace leaves the previous generation and its WAL
  readable. Valid WAL frames replay even when the manifest count is from the
  previous snapshot; the next flush updates the count.

Exact sharded search currently costs one fanout plus merge. On 512 x 64D,
4 shards: recall@10 **1.0**, 4.12 ms vs 2.30 ms flat. The first win is the
boundary and durability, not latency. Parallel fanout changes the constant, not
the contract: use `search_workers` for multi-core hosts.

A read-only handle can use `load_vectors=False` with a graph shard set. It keeps
the persisted graph blobs and skips decoded vectors, so search works but `get`
fails closed. This is the product counterpart to
`stream_scale --graph-index-only`.

The product-level fanout benchmark opens an existing shard directory through
`ShardedDB`:

```bash
python -m experiments.product_fanout --root /tmp/product-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 1,2,4,8 \
  --ef-search 256 --warmup \
  --out labs/data/product_fanout_sift1m_vectors.json
```

Add `--index-only` for the graph-index-only load. On true SIFT 1M, 8 compact
graph shards, `M=12`, the product handle gives 1.000 recall and 3.70 ms p50 /
279 QPS with one worker; four workers give 2.13 ms p50 / 477 QPS at 1.87 GB
RSS. With four workers, the index-only handle uses 0.95 GB RSS and gives
2.14 ms p50 / 474 QPS. On true SIFT 10M, 8 compact graph shards, the index-only
handle gives 0.996 recall, 4.99 ms p50 / 205 QPS with one worker and 2.68 ms
p50 / 375 QPS with four workers at 8.76 GB RSS. A full-vector 10M product
handle does not fit the 15 GB test host because it decodes every shard.

Add `--batch-queries` to the product benchmark to exercise
`ShardedDB.search_batch`. The benchmark reports `batch_ms` and batch QPS rather
than a per-query p50. On true SIFT 1M, 8 compact graph shards, four workers,
the batch path is 1.56x the per-query product throughput at the same RSS; see
`labs/reports/T245_SHARDEDDB_BATCH.md` for the measured table.

`ShardedDB` loads every shard at open; `search_workers` parallelizes queries
across the loaded shards. The bounded group residency in
`experiments.stream_scale` is a separate harness path.

## Bounded product search (T240)

`ShardedDB` opens every shard at construction. For a large full-vector set,
use `ShardedSearch` instead. It keeps only `resident_shards` decoded at once,
fans a batch out to each resident group, merges by `(distance, key)`, and
unloads the group before loading the next one:

```python
from mycelium import ShardedSearch

search = ShardedSearch(
    "/data/sift10m",
    resident_shards=2,
    search_workers=4,
)
hits = search.search_batch(queries, k=10, ef_search=256)
```

Every loaded shard is checked against its manifest SHA-256, count, dimension,
codec, lane visibility, and key routing. `verify_checksums=False` skips the
SHA-256 pass when the caller already verified the directory. `search()` is a
one-query batch; `get()` loads one shard. The class is read-only; it holds a
shared `<root>.lock`, never rewrites a shard or manifest, and keeps shard WALs
intact. `search.last_timing` separates group load time from search time, and
`search.last_total_query_ms` holds per-query search latency.

Pass `load_vectors=False` for graph search without decoded vectors. The CLI
runner is `python -m experiments.product_fanout ... --resident-shards N`;
receipts and reproduce commands are in `labs/reports/T240_BOUNDED_PRODUCT.md`.

For throughput, pass `batch_queries=True` to `search_batch()`. Each resident
shard then receives the whole query list through `nearest_batch()`, which lets
the graph index share one FAISS batch. Batch timing is wall time for the whole
query list in `last_timing["batch_s"]` and `last_batch_ms`; it is not a
per-query p50. The benchmark flag is
`python -m experiments.product_fanout ... --batch-queries`.

## Guarantees

- stable key-to-shard routing for a fixed `ShardSpec`
- one writer or multiple shared readers per root lock
- per-shard checksum verification on load
- exact global top-k merge on local flat shards
- deleted keys stay absent after reload
- generation-atomic shard + manifest flush (the manifest is the commit point)
- read-only handles never repair or truncate shard WALs

## Not guaranteed yet

- cross-shard transactions
- online rebalancing
- replication or consensus
- network shard calls
- a single query snapshot across shards

Those are future layers. The manifest and `ShardSpec` hash are the stable
contract they will extend.

## Portable export and Node fanout (T38)

`ShardedDB.export_portable(directory)` writes:

```text
portable/
  manifest.json          # mycelium-shard-portable@1
  shard-000.mycs         # normal MYCS3
  shard-001.mycs
  ...
```

The top manifest carries the `ShardSpec` hash, `lane_visibility`, the shared
`lane` and `space`, and per-shard SHA-256. Each `MYCS3` carries its own checksum
and lane visibility. A private sharded lane fails the portable export closed
unless `release_lane=True`; the release is recorded as `"public"` in the top
manifest and every shard. The Node reader
`integrations/vant/lib/sharded-snapshot.js` verifies both, loads every shard,
and merges top-k with the shard id attached.

On 512 x 64D, 4 compact shards: 93 B/code, 0.0506 MB, Node load 10.3 ms,
Node search 8.8 ms for 24 queries. Top-1 is exact on all queries; recall@10 is
0.9958 against the original-vector source because the portable reader searches
decoded codes. There are no network key-hash shards; vector-aware shards and
remote `MYCS4` readers are separate contracts.

## Bounded counts (T73)

`ShardedDB.count` reads every shard and counts keys that match the supplied
bounds and payload predicate. It is exact, but it is not a single query
snapshot across shards: concurrent writes can make shards disagree.

```python
assert db.count() == 128
assert db.count(prefix="doc-01", after="doc-0100", before="doc-0110") == 9
assert db.count({"bucket": 0}) == 19
```

The Node CLI accepts a portable shard directory for `count`:

```bash
node integrations/vant/bin/mycelium-db.js count portable/   --prefix doc-01 --after doc-0100 --before doc-0110 --json
```

It returns `kind: "sharded"` and `shard_count` alongside `count`.
