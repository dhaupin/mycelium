---
permalink: vector-shards
layout: default
title: "Vector-aware sharding"
description: "mycelium/vector_shard.py partitions records by vector space instead of by key hash."
---

# Vector-aware sharding

`mycelium/vector_shard.py` partitions records by vector space instead of by key
hash. A deterministic k-means model assigns each vector to its nearest centroid;
a query probes only the nearest `nprobe` shards and merges their top-k results.

The key-hash `ShardedDB` remains the storage-routing default. Vector sharding is
a separate, explicit layout: it changes which shard owns a record, so it cannot
be mixed with a key-hash manifest.

## Train and route

```python
from mycelium import train_vector_shards

spec = train_vector_shards(vectors, shards=8, seed=0)
print(spec.shard_for([0.1, 0.2, 0.3]))
print(spec.route(query, nprobe=2))
print(spec.route_batch(queries, nprobe=2))
```

`train_vector_shards()` uses deterministic k-means with a seeded k-means++
initialization. It rejects `shards > len(vectors)`, an empty input, a dimension
mismatch, or an unknown metric. `l2` and `cosine` are supported for routing;
centroids are trained with squared L2. `route_batch()` returns one routed
shard list per query and computes all centroid distances in one batched pass;
its order matches looping `route()`.

CLI:

```bash
mycelium vector-shard-train --input vectors.jsonl --shards 8 \
  --dim 64 --seed 0 --output spec.json
mycelium vector-shard-route --spec spec.json \
  --vector '[0.1, 0.2, 0.3]' --nprobe 2
```

`vectors.jsonl` can contain bare arrays or objects with a `vector` field.

## Partition and search

```python
from mycelium import partition_records, search_vector_shards

groups = partition_records(spec, records)  # records are (key, vector, payload)
hits = search_vector_shards(spec, shards, query, k=10, nprobe=2)
```

`partition_records()` routes vectors in bounded chunks with one batched
distance pass per chunk. `search_vector_shards()` asks each routed shard for
its top `k`, merges by `(distance, key)`, and returns
`VectorShardMatch(key, distance, payload, shard)`. `search_workers=N` searches
up to N routed shards at once; the merge and tie order are unchanged. The
default is 1.

`nprobe=None` probes every shard for an exact fanout. A smaller `nprobe` reduces
work and can reduce recall; the caller chooses the trade-off. The function does
not claim recall it did not measure.

Routing and the per-shard IVF probe are separate controls:

```python
# Probe 4 shards; each IVF shard scans 16 of its own lists.
hits = search_vector_shards(
    spec, shards, query, k=10, nprobe=4, index_nprobe=16
)
```

Without `index_nprobe`, each shard keeps the probe count it was built with.
`index_nprobe` must be a positive integer and is forwarded only to the shard
index. It does not change routing. A 32-shard SIFT 1M receipt shows why the
distinction matters: `nlist=256` per 31k-vector shard caps recall at 0.83 even
when every shard is probed. `nlist=32` with `nprobe=16` and `index_nprobe=16`
reaches 0.993 at 19.73 ms p50; probing all 32 shards reaches 0.994 at 35.60 ms.
The graph lane reaches 1.000 at 3.67 ms sequential and 1.80 ms with four-worker
bounded fanout. See `labs/reports/T233_VECTOR_SHARD_ROUTING.md`.

## VectorShardedDB

```python
from mycelium import VectorShardedDB

db = VectorShardedDB.create(
    "./vector-shards",
    records,
    shards=8,
    dim=64,
    seed=0,
)
db.put("doc-9", vector, {"title": "new"})
hits = db.search(query, k=10, nprobe=2)
db.close()

loaded = VectorShardedDB.open("./vector-shards", readonly=True)
print(loaded.stats())

# Parallel fanout over routed shards.
hits = loaded.search(query, k=10, nprobe=2, search_workers=2)

# Batched search: route all queries once and call each shard's batch path.
rows = loaded.search_batch(queries, k=10, nprobe=2, batch_queries=True)
```

`search_batch()` returns one top-k list per query in input order. The default
keeps the per-query `search()` path. `batch_queries=True` routes all queries
with one distance pass, sends each shard's query group to `nearest_batch()`
once, and merges each query by `(distance, key)`. `nprobe`, `index_nprobe`, and
`search_workers` keep the same meaning as in `search()`; empty input returns
`[]`.

`VectorShardedDB.open(..., readonly=True, load_vectors=False)` skips decoded
vectors for graph shards; search still works, but `get` fails closed.

The directory contains one `MyceliumKV` snapshot per shard plus `manifest.json`:

```json
{
  "schema": "mycelium-vector-shard-db@1",
  "spec": {"dim": 64, "shards": 8, "centroids": [], "metric": "l2"},
  "spec_hash": "...",
  "storage": {"index": "flat"},
  "shards": [
    {"id": 0, "file": "shard-000.myc", "count": 10, "sha256": "..."}
  ]
}
```

On open, the database verifies the manifest schema, spec hash, each shard
SHA-256 and dimension, and rejects a duplicate key across shards. It trusts the
recorded shard assignment instead of re-routing decoded vectors: compact
snapshots store decoded vectors, and a decoded vector can cross a routing
boundary. Moving a key to a different vector deletes it from the old shard
before writing the new one. `put_many()` groups a batch by routed shard, writes
one WAL frame per shard, and keeps the last value for duplicate keys.

One `<root>.lock` sidecar beside the directory allows one exclusive writer or
several shared readers. Read-only opens load shards with `repair_wal=False`, so
they never truncate a shard WAL. `flush()` writes each changed shard to a new
generation file (`shard-000.g<token>.myc`; the first flush uses `shard-000.myc`)
and replaces `manifest.json` last as the commit point. Unchanged shards keep
their file. Close handles with `close()` or a `with` block to release the lock.

## MYCS4 export and remote fanout

`VectorShardedDB.export_portable()` writes one MYCS4 file per shard plus a
centroid manifest. The range reader opens only headers and manifests, routes a
query to `nprobe` shards, reads each probed shard's code section once, and
fetches keys and payloads only for the local top-k:

```python
from mycelium import VectorShardedRemote

db.export_portable("./vector-shards-portable", format="mycs4")
remote = VectorShardedRemote.open("./vector-shards-portable")
hits = remote.search(query, k=10, nprobe=1)
print(remote.stats()["bytes_fraction"])
```

A 2,000 x 64D, 4-shard, 100-query receipt reads 18.1% / 36.1% / 71.9% of the
snapshot at `nprobe` 1 / 2 / 4, with recall 0.396 / 0.672 / 0.996. The code
section is the dominant read; keys and payloads are only fetched for the
returned top-k. Receipt: `labs/data/vector_fanout_receipt.json`; report:
`labs/reports/S3_STREAM.md`.

## Streaming build

`experiments/vector_stream_scale.py` is the bounded-memory builder for large
corpora. It trains the routing spec on a bounded sample, writes fixed blocks,
builds one shard at a time, searches only routed shards, and exports MYCS4:

```bash
# True SIFT subset: exact truth is computed over the selected rows.
python -m experiments.vector_stream_scale \
  --corpus sift10m --data-dir /workspace/data/sift10m-bigann.hdf5 \
  --count 1000000 --queries 100 --shards 32 \
  --index e8ivf --nlist 32 --index-nprobe 8 \
  --nprobe-sweep 1,2,4,8,16,32 \
  --train-sample 50000 --batch 50000 --compact --warm-index \
  --root /tmp/vector-1m --portable /tmp/vector-1m-portable \
  --out labs/data/vector_shard_sift1m_32_n32.json
```

`--nprobe-sweep` reuses one build for several routing probe counts. The first
entry is the primary receipt; every entry is recorded under `sweeps`. A
non-synthetic corpus needs `sha256`; pass `--corpus-sha256` to avoid hashing a
large HDF5 file on every run.

A 1M synthetic clustered receipt (8 shards, `nprobe=1`) builds in 87 s at
2.57 GB peak RSS, writes a 118.9 MB MYCS4 snapshot, recalls 1.000 while the
writable rows are present, and recalls 0.949 after compact reopen. The first
range query reads 20.4 MB, 17.1% of the snapshot; probing more shards does not
raise the compact-codec recall. A `--no-compact` control keeps exact rows and
recalls 1.000 after reopen at p50 10.15 ms, but its local store is 322 MB
(2.7x). The nprobe sweep is in `labs/data/vector_stream_1m_sweep.json` and the
report is `labs/reports/T190_VECTOR_STREAM.md`.

`ShardedDB.export_portable(format="mycs4")` writes the same per-shard MYCS4
format for key-hash shards. `ShardedDB.load_portable()` intentionally rejects
it; use a MYCS4 range reader instead.

## Limits

- Centroids are static. Rebalancing or retraining is an explicit rebuild; there
  is no online migration.
- Search is a bounded fanout over local shards, not a distributed query plan.
- There is no cross-shard replication, transaction, or consistency protocol. One-way local database replication is a separate feature.
- The default `nprobe=None` probes all shards. Use a measured recall target
  before lowering it in production.
