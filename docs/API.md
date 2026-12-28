---
permalink: api
layout: default
title: "API reference"
description: "The public Python and Node collection, search, filter, and lifecycle surfaces."
---

# API reference

Mycelium has one core package (`mycelium`) and one optional extension package
(`mycelium_ext`). Importing `mycelium` never imports extensions, research code,
the web site, or optional graph/plot dependencies.

## Quick start

Run the [quickstart](/mycelium/install) first, then add a payload filter:

```python
with MyceliumDB.open("notes.npz", dim=8, compact=True) as db:
    hits = db.search(vector, k=5, where={"group": 1})
```

## Collection handles

`mycelium.Collection` is the runtime-checkable protocol shared by local and
sharded handles. `open_collection(path, **options)` selects a built-in handle
from the path:

- a local snapshot path opens `MyceliumDB` (writable unless `readonly=True`);
- a portable `MYCS1`-`MYCS4` file opens `MyceliumDB` read-only;
- a key-sharded directory opens `ShardedDB` (a portable export opens it
  read-only);
- a vector-sharded directory opens `VectorShardedDB`, or
  `VectorShardedRemote` for a portable export.

`collection_capabilities(handle)` returns JSON-safe facts: `kind`, `dim`,
`count`, `shards`, `writable`, `readonly`, and a `supports` map for search,
filters, batch search, count, scan, writes, transactions, backup, branches,
portable export, and range reads. Handles also report `index`, `format`,
`space`, `lane_visibility`, `resident_shards`, `search_workers`, or `metric`
when they expose it.

Common operations:

| Operation | Shape |
| --- | --- |
| `len(handle)` | record count |
| `handle.get(key)` | `(vector, payload)` or `KeyError` |
| `handle.search(vector, k=10, where=None)` | ranked `Match` results |
| `handle.search_batch(vectors, k=10, where=None)` | one result list per query |
| `handle.count(where=None, *, prefix=None, after=None, before=None, start=None, end=None)` | exact count |
| `handle.scan(prefix=None, where=None, limit=100, after=None, before=None, reverse=False, include_vectors=False, start=None, end=None)` | key-ordered page |
| `handle.stats()` | JSON-safe store facts |
| `handle.close()` | release the handle and flush when writable |

Not every handle supports every row: `VectorShardedRemote` omits `get`,
`search_batch`, `count`, and `scan`, while the resident `ShardedSearch` reader
omits `count` and `scan`; `collection_capabilities(handle)` reports the exact set.
Local handles return `Match(key, distance, payload)` tuples. Sharded and
vector-sharded handles return `(key, distance, payload, shard)` tuples, with
`shard` added. Payloads are copied. `distance` is squared L2 on local collection
handles. The Node `MyceliumSnapshot` `search()` returns `distance` as squared L2
and `score` as cosine. The Vant JSON sidecar
(`integrations/vant/srv/mycelium-sidecar`) returns `distance = 1 - cosine`; read
the metric field or connector docs when mixing surfaces.

## Filters

Filters are strict JSON predicates. Supported operators are equality, `$eq`,
`$ne`, `$in`, `$nin`, `$gt`, `$gte`, `$lt`, `$lte`, `$exists`, `$and`, and
`$or`. A loaded payload index returns exact candidates where possible;
conservative plans still evaluate the full predicate. Filtering always runs
before vector ranking, including on sharded and vector-sharded handles.

## Writes and durability

- `put`, `put_many`, `write_batch`, `delete`, `delete_many`, `delete_where`,
  `update`, `update_where`, `update_range`, and `delete_range` are durable when
  the store has a WAL or auto-flush enabled.
- `transaction()` stages puts/deletes and commits through one WAL frame.
- `compare_and_set` and `delete_if` are conditional single-key writes.
- One writer owns a path; read-only handles take a shared lock and never repair
  a torn WAL.
- `restore()` uses an fsynced intent marker so recovery after a crash is
  deterministic.
- Vectors and payloads are copied at public write and read boundaries. Mutating
  a caller array or returned payload cannot corrupt stored state.

## Indexes and lanes

`MyceliumKV` accepts `index` values `auto`, `flat`, `d4`, `d4pq`, `e8pq`,
`ivf`, `e8ivf`, and optional `graph`. `auto` stays exact below 50,000 records,
then selects `e8ivf` for 8-aligned dimensions, `ivf` for 4-aligned dimensions,
and `flat` otherwise. Compact stores default to `packed-d4` for 4-aligned
dimensions that are not 8-aligned, and `packed-residual-e8` otherwise (which
needs an 8-aligned dimension unless `compact_codec` changes it); set
`compact_codec` to `packed-d4`, `packed-e8`, `scalar-int8`,
`packed-residual-e8`, `packed-residual-e8-hp`, or `packed-residual-e8-e8`.
`select_lane()` picks a measured lane; `include_high_recall=True`,
`near_exact=True`, `min_recall >= 0.999`, or `kernel="e8-hp"`/`"e8-e8"` opens
the opt-in high-recall rows. See [HIGH_RECALL.md](/mycelium/high-recall).

`search()` accepts `where`, `source="vectors"|"codes"`, and index options such
as `nprobe`, `candidates`, and `probes`. `search_with_budget()` returns matches
plus a `SearchExplain`; `plan_filter()` reports the chosen candidate plan.

## Operations

- `backup`, `restore`, `verify`, `branch`, `branch_store`, and
  `export_portable` / `import_portable` cover local operations.
- `BackupStore` manages named snapshots with `verify`/`prune`; `BranchStore`
  manages branches; `ChangeFeed` adds `verify`/`prune` and
  `get_checkpoint`/`set_checkpoint`. `compare` and `replicate` copy changes
  between stores.
- `ShardedDB` routes keys by SHA-256; `VectorShardedDB` routes by vector
  centroids. Both expose filtered search, count, and scan.
- Optional `mycelium_ext` owns SQL adapters/connectors, the JSON HTTP API
  (routes in [HTTP_API.md](/mycelium/http-api)), and `/srv`. See the extension
  docs before adding a custom adapter, connector, or function.

## Node

`mycelium-db` exports the writable snapshot and search library, a CLI, and
Vant connectors. The snapshot library reads and writes all six registered
codecs, accepts `where` filters, and exposes `searchBatch()`. The HTTP Vant
connector exposes `searchAsync`, `searchBatchAsync`, `getAsync`, `getManyAsync`,
`scanAsync`, `countAsync`, and maintenance methods; the local snapshot connector
exposes `searchAsync`, `searchBatchAsync`, `addAsync`/`addBulk`,
`deleteAsync`/`deleteBulk`, `compact`, and `close`; writes need `write: true`.
See [the Vant guide](https://github.com/dhaupin/mycelium/blob/main/integrations/vant/README.md).
