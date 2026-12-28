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

That is deterministic across processes and languages, independent of Python's
randomized `hash()`, and stable while `shard_count` is unchanged.

A **search partition** inside an index (an IVF cell, graph neighborhood, etc.)
is not a storage shard. Vector-aware sharding creates storage shards by vector
space; see [VECTOR_SHARDS.md](/mycelium/vector-shards).

## Collections are not shards

A sidecar collection (T72) is a namespace inside one process: one store file,
one dimension, one index, and no key fanout. A search never crosses
collections. A shard is a key-hashed subset of one collection's keys, with a
manifest and a cross-shard merge; never use one as the other.

## Layout

```text
db/
  manifest.json
  shard-000.myc
  shard-001.myc
  ...
```

`manifest.json` carries:

- schema `mycelium-shard-manifest@1`, `ShardSpec` (`mycelium-shard@1`) with
  `dim`, `shards`, `key_hash`, and the spec hash
- storage options including `lane_visibility`
- per-shard id, file name, count, and SHA-256

Each shard is a normal `MyceliumKV` snapshot with its own WAL. One `<root>.lock`
sidecar holds an exclusive writer lock or shared reader locks, like
`MyceliumDB`'s `<db>.lock`. Close a handle or use `with ShardedDB(...)` to
release it. Read-only opens use `repair_wal=False`, so they never truncate a
shard WAL.

## Operations

- `put` / `get` / `delete` route to one shard by key.
- `put_many` groups by shard and writes each group once.
- `search` asks every shard for `k`, merges by distance, and returns top-k with
  the shard id; `where` prefilters each shard. `search_workers=N` (default 1)
  fans out to N shards; results sort by `(distance, key)`.
- `search_batch(queries, k=10, search_workers=None, batch_queries=False, where=None)`
  returns one top-k list per query; `where` prefilters each shard. Default calls
  `search` per query; `batch_queries=True` sends the list to each shard's
  `nearest_batch`, then merges by `(distance, key)`. See `ShardedSearch.search_batch`.
- `count(where=None, *, prefix=None, after=None, before=None, start=None,
  end=None)` counts across shards, applying the same key bounds and payload
  filter as `MyceliumDB`.
- `flush` writes only changed shards to new files: `shard-000.myc` first, then
  `shard-000.g<token>.myc`; unchanged shards keep their file. It writes
  `manifest.json` atomically as the commit point, then removes old generation
  files and WALs. A crash before the manifest replace leaves the previous
  generation readable; valid WAL frames replay even when the manifest count is
  from the previous snapshot, and the next flush updates the count.

Exact sharded search costs one fanout plus merge. On 512 x 64D, 4 shards:
recall@10 **1.0**, 4.12 ms vs 2.30 ms flat. The first win is boundary and
durability, not latency; `search_workers` adds multi-core parallelism without
changing the contract.

A read-only handle can use `load_vectors=False` with graph shards: it keeps
persisted graph blobs and skips decoded vectors, so search works but `get` fails
closed. This is the product counterpart to `stream_scale --graph-index-only`.

The product fanout benchmark opens an existing shard directory via `ShardedDB`:

```bash
python -m experiments.product_fanout --root /tmp/product-sift1m \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --k 10 --workers 1,2,4,8 \
  --ef-search 256 --warmup \
  --out labs/data/product_fanout_sift1m_vectors.json
```

Add `--index-only` for the graph-index-only load. On true SIFT 1M, 8 compact
graph shards, `M=12`, the product handle gives 1.000 recall and 3.70 ms p50 /
279 QPS with one worker; four workers give 2.13 ms p50 / 477 QPS at 1.87 GB RSS.
The index-only handle uses 0.95 GB RSS and gives 2.14 ms p50 / 474 QPS. On true
SIFT 10M, 8 compact graph shards, index-only gives 0.996 recall, 4.99 ms p50 /
205 QPS with one worker and 2.68 ms p50 / 375 QPS with four at 8.76 GB RSS. A
full-vector 10M handle does not fit the 15 GB test host because it decodes every
shard.

Add `--batch-queries` to exercise `ShardedDB.search_batch`. The benchmark reports
`batch_ms` and batch QPS rather than a per-query p50. On true SIFT 1M, 8 compact
graph shards, four workers, batch throughput is 1.56x the per-query path at the
same RSS; see `labs/reports/T245_SHARDEDDB_BATCH.md` for the measured table.

`ShardedDB` loads every shard at open; `search_workers` parallelizes queries
across loaded shards. Bounded residency in `experiments.stream_scale` is a
separate harness path.

## Bounded product search (T240)

`ShardedDB` opens every shard at construction. For a large full-vector set, use
`ShardedSearch`: it keeps only `resident_shards` decoded at once, fans a batch
out to each group, merges by `(distance, key)`, and unloads each group:

```python
from mycelium import ShardedSearch

search = ShardedSearch(
    "/data/sift10m",
    resident_shards=2,
    search_workers=4,
)
hits = search.search_batch(queries, k=10, ef_search=256)
```

Every loaded shard is checked against manifest SHA-256, count, dimension,
codec, lane visibility, and routing; `verify_checksums=False` skips the SHA-256
pass. `search()` is a one-query batch and `get()` loads one shard. The class is
read-only: it holds a shared `<root>.lock`, never rewrites shards or manifests,
and keeps shard WALs intact. `search.last_timing` separates load from search;
`search.last_total_query_ms` holds per-query latency. Pass `load_vectors=False`
for graph search without vectors and `batch_queries=True` to send the list
through `nearest_batch()`; batch wall time is `last_timing["batch_s"]`/
`last_batch_ms`, not a per-query p50. CLI:
`python -m experiments.product_fanout ... --resident-shards N`
([report](https://github.com/dhaupin/mycelium/blob/main/labs/reports/T240_BOUNDED_PRODUCT.md)).

## Guarantees

- stable key-to-shard routing for a fixed `ShardSpec`
- one writer or multiple shared readers per root lock
- per-shard checksum verification on load
- exact global top-k merge on local flat shards; deleted keys stay absent
- generation-atomic shard + manifest flush (the manifest is the commit point)
- read-only handles never repair or truncate shard WALs

## Not guaranteed yet

- cross-shard transactions, online rebalancing, replication or consensus
- network shard calls, or a single query snapshot across shards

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

Pass `format="mycs4"` to write `.mycs4` shards instead of `.mycs` (default
`mycs3`). The top manifest carries `ShardSpec` hash, `lane_visibility`, shared
lane and space, format, and per-shard SHA-256; each shard file carries its own
checksum and lane visibility. A private sharded lane fails closed unless
`release_lane=True`; release is recorded as `"public"` in the top manifest and
every shard. The Node reader `integrations/vant/lib/sharded-snapshot.js`
verifies both, loads every shard, and merges top-k with the shard id attached.

On 512 x 64D, 4 compact shards: 93 B/code, 0.0506 MB, Node load 10.3 ms and
8.8 ms search for 24 queries, exact top-1, recall@10 0.9958 against the
original-vector source because the portable reader searches decoded codes.
There are no network key-hash shards; vector-aware shards and remote `MYCS4`
readers are separate contracts.

## Bounded counts (T73)

`ShardedDB.count` reads every shard and counts keys matching the bounds and
predicate. It is exact, but not a single query snapshot across shards:
concurrent writes can make shards disagree.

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
