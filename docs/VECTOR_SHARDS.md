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
```

`train_vector_shards()` uses deterministic k-means with a seeded k-means++
initialization. It rejects `shards > len(vectors)`, an empty input, a dimension
mismatch, or an unknown metric. `l2` and `cosine` are supported for routing;
centroids are trained with squared L2.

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

`search_vector_shards()` asks each routed shard for its top `k`, merges by
`(distance, key)`, and returns `VectorShardMatch(key, distance, payload, shard)`.
`nprobe=None` probes every shard for an exact fanout. A smaller `nprobe` reduces
work and can reduce recall; the caller chooses the trade-off. The function does
not claim recall it did not measure.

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
```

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
SHA-256 and dimension, and that every key sits in the shard of its nearest
centroid. A misplaced key or edited snapshot fails closed. Moving a key to a
different vector deletes it from the old shard before writing the new one.

## Limits

- Centroids are static. Rebalancing or retraining is an explicit rebuild; there
  is no online migration.
- Search is a bounded fanout over local shards, not a distributed query plan.
- There is no replication, cross-shard transaction, or consistency protocol.
- The default `nprobe=None` probes all shards. Use a measured recall target
  before lowering it in production.
